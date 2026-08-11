"use strict";

const crypto = require("crypto");
const fs = require("fs");
const http = require("http");

const AUTHORIZATION_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth";
const TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token";
const REVOKE_ENDPOINT = "https://oauth2.googleapis.com/revoke";
const YOUTUBE_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly";

function codeChallengeForVerifier(verifier) {
  return crypto.createHash("sha256").update(verifier, "ascii").digest("base64url");
}

function resolveClientConfig({
  env = process.env,
  candidateFiles = [],
  readFile = (file) => fs.readFileSync(file, "utf8"),
} = {}) {
  const envClientId = String(env.RELAY_GOOGLE_CLIENT_ID || "").trim();
  if (envClientId) {
    return {
      clientId: envClientId,
      clientSecret: String(env.RELAY_GOOGLE_CLIENT_SECRET || "").trim() || null,
      source: "environment",
    };
  }
  for (const file of candidateFiles) {
    try {
      const parsed = JSON.parse(readFile(file));
      // A web client cannot use a dynamic loopback redirect. Accept only the
      // downloaded Desktop shape, or a deliberately flat local config.
      const values = parsed.installed || (parsed.web ? null : parsed);
      if (!values) continue;
      const clientId = String(values.client_id || values.clientId || "").trim();
      if (!clientId) continue;
      return {
        clientId,
        clientSecret: String(values.client_secret || values.clientSecret || "").trim() || null,
        source: file,
      };
    } catch { /* try the next publisher-provided location */ }
  }
  return null;
}

function buildAuthorizationUrl({ clientId, redirectUri, state, codeChallenge }) {
  const url = new URL(AUTHORIZATION_ENDPOINT);
  url.search = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    response_type: "code",
    scope: YOUTUBE_READONLY_SCOPE,
    access_type: "offline",
    prompt: "consent",
    include_granted_scopes: "false",
    state,
    code_challenge: codeChallenge,
    code_challenge_method: "S256",
  }).toString();
  return url.toString();
}

function readAuthorizationResponse(callbackUrl, { redirectUri, state }) {
  const actual = new URL(callbackUrl);
  const expected = new URL(redirectUri);
  if (actual.origin !== expected.origin || actual.pathname !== expected.pathname) {
    throw new Error("El callback de Google no coincide con el esperado.");
  }
  if (actual.searchParams.get("state") !== state) {
    throw new Error("El estado de seguridad de Google no coincide.");
  }
  const oauthError = actual.searchParams.get("error");
  if (oauthError) {
    if (oauthError === "access_denied") {
      throw new Error("Cancelaste el acceso en Google.");
    }
    throw new Error(`Google rechazó la autorización: ${oauthError}`);
  }
  const code = actual.searchParams.get("code");
  if (!code) throw new Error("Google no devolvió un código de autorización.");
  return { code };
}

async function readJsonResponse(response, fallbackMessage) {
  let payload = {};
  try { payload = await response.json(); } catch { payload = {}; }
  if (!response.ok) {
    const detail = payload.error_description || payload.error || fallbackMessage;
    throw new Error(String(detail));
  }
  return payload;
}

async function exchangeAuthorizationCode({
  clientId,
  clientSecret,
  code,
  codeVerifier,
  redirectUri,
  fetchImpl = globalThis.fetch,
  now = Date.now,
  signal,
}) {
  const form = new URLSearchParams({
    client_id: clientId,
    code,
    code_verifier: codeVerifier,
    grant_type: "authorization_code",
    redirect_uri: redirectUri,
  });
  if (clientSecret) form.set("client_secret", clientSecret);
  const response = await fetchImpl(TOKEN_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
    signal,
  });
  const payload = await readJsonResponse(response, "Google no pudo crear la sesión.");
  return {
    ...payload,
    expires_at: now() + Number(payload.expires_in || 0) * 1000,
  };
}

async function refreshAccessToken({
  clientId,
  clientSecret,
  refreshToken,
  fetchImpl = globalThis.fetch,
  now = Date.now,
  signal,
}) {
  const form = new URLSearchParams({
    client_id: clientId,
    refresh_token: refreshToken,
    grant_type: "refresh_token",
  });
  if (clientSecret) form.set("client_secret", clientSecret);
  const response = await fetchImpl(TOKEN_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form.toString(),
    signal,
  });
  const payload = await readJsonResponse(response, "Google no pudo renovar la sesión.");
  return {
    ...payload,
    refresh_token: payload.refresh_token || refreshToken,
    expires_at: now() + Number(payload.expires_in || 0) * 1000,
  };
}

async function revokeToken(token, { fetchImpl = globalThis.fetch, signal } = {}) {
  if (!token) return;
  const response = await fetchImpl(REVOKE_ENDPOINT, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ token }).toString(),
    signal,
  });
  if (!response.ok) throw new Error("Google no pudo revocar la sesión.");
}

function browserResultPage({ ok, message }) {
  const color = ok ? "#c9f73f" : "#ff7a83";
  return `<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Relay</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#0b0b0d;color:#f5f5f2;font:16px system-ui,sans-serif}
main{max-width:34rem;padding:3rem;text-align:center}i{display:inline-block;width:.75rem;height:.75rem;border-radius:50%;background:${color};box-shadow:0 0 1.5rem ${color}}
h1{margin:1.25rem 0 .6rem;font-size:1.8rem}p{margin:0;color:#a8a8a4;line-height:1.6}</style></head>
<body><main><i></i><h1>${ok ? "Autorización recibida" : "No se pudo conectar"}</h1><p>${message}</p></main></body></html>`;
}

async function startDesktopAuthorization({
  clientId,
  clientSecret,
  openExternal,
  fetchImpl = globalThis.fetch,
  timeoutMs = 5 * 60 * 1000,
  signal,
}) {
  if (!clientId) throw new Error("Esta versión de Relay no tiene configurado Google OAuth.");
  const codeVerifier = crypto.randomBytes(64).toString("base64url");
  const state = crypto.randomBytes(32).toString("base64url");
  let settle;
  const callbackResult = new Promise((resolve, reject) => { settle = { resolve, reject }; });
  let settled = false;

  const server = http.createServer((request, response) => {
    if (settled) {
      response.writeHead(410, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Esta autorización ya terminó.");
      return;
    }
    let callbackUrl;
    try {
      callbackUrl = new URL(request.url, redirectUri);
    } catch {
      response.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Solicitud inválida.");
      return;
    }
    const expectedUrl = new URL(redirectUri);
    if (callbackUrl.pathname !== expectedUrl.pathname) {
      response.writeHead(404, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Ruta no encontrada.");
      return;
    }
    // An unrelated process must not be able to terminate the pending flow.
    // Only a callback carrying our unguessable state may settle it.
    if (callbackUrl.searchParams.get("state") !== state) {
      response.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      response.end("Estado de seguridad inválido.");
      return;
    }
    try {
      const result = readAuthorizationResponse(callbackUrl.toString(), { redirectUri, state });
      settled = true;
      response.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      response.end(browserResultPage({
        ok: true,
        message: "Relay está verificando el acceso. Ya puedes volver a la app.",
      }));
      settle.resolve(result);
    } catch (error) {
      settled = true;
      response.writeHead(400, { "Content-Type": "text/html; charset=utf-8" });
      response.end(browserResultPage({
        ok: false,
        message: "Vuelve a Relay para intentarlo otra vez.",
      }));
      settle.reject(error);
    }
  });

  await new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      server.removeListener("error", reject);
      resolve();
    });
  });
  const address = server.address();
  const redirectUri = `http://127.0.0.1:${address.port}/oauth2/callback`;
  const authorizationUrl = buildAuthorizationUrl({
    clientId,
    redirectUri,
    state,
    codeChallenge: codeChallengeForVerifier(codeVerifier),
  });

  const operationController = new AbortController();
  const stop = (error) => {
    if (!operationController.signal.aborted) operationController.abort(error);
    if (!settled) {
      settled = true;
      settle.reject(error);
    }
  };
  const cancel = () => {
    const error = signal?.reason instanceof Error
      ? signal.reason
      : new Error("Autorización cancelada.");
    if (!error.name || error.name === "Error") error.name = "AbortError";
    stop(error);
  };
  if (signal) {
    if (signal.aborted) cancel();
    else signal.addEventListener("abort", cancel, { once: true });
  }
  const timer = setTimeout(() => {
    const error = new Error("La autorización de Google agotó el tiempo de espera.");
    error.name = "TimeoutError";
    stop(error);
  }, timeoutMs);

  try {
    await openExternal(authorizationUrl);
    const { code } = await callbackResult;
    return await exchangeAuthorizationCode({
      clientId,
      clientSecret,
      code,
      codeVerifier,
      redirectUri,
      fetchImpl,
      signal: operationController.signal,
    });
  } finally {
    clearTimeout(timer);
    if (signal) signal.removeEventListener("abort", cancel);
    await new Promise((resolve) => server.close(() => resolve()));
  }
}

module.exports = {
  AUTHORIZATION_ENDPOINT,
  TOKEN_ENDPOINT,
  REVOKE_ENDPOINT,
  YOUTUBE_READONLY_SCOPE,
  buildAuthorizationUrl,
  codeChallengeForVerifier,
  exchangeAuthorizationCode,
  readAuthorizationResponse,
  refreshAccessToken,
  resolveClientConfig,
  revokeToken,
  startDesktopAuthorization,
};
