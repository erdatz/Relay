"use strict";

const assert = require("node:assert/strict");
const http = require("node:http");
const test = require("node:test");

const {
  buildAuthorizationUrl,
  codeChallengeForVerifier,
  exchangeAuthorizationCode,
  readAuthorizationResponse,
  refreshAccessToken,
  resolveClientConfig,
  startDesktopAuthorization,
} = require("../youtube-oauth.js");

test("desktop authorization uses PKCE, loopback callback and read-only YouTube scope", () => {
  const verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk";
  assert.equal(
    codeChallengeForVerifier(verifier),
    "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
  );

  const url = new URL(buildAuthorizationUrl({
    clientId: "relay.apps.googleusercontent.com",
    redirectUri: "http://127.0.0.1:43191/oauth2/callback",
    state: "state-123",
    codeChallenge: codeChallengeForVerifier(verifier),
  }));

  assert.equal(url.origin + url.pathname, "https://accounts.google.com/o/oauth2/v2/auth");
  assert.equal(url.searchParams.get("response_type"), "code");
  assert.equal(url.searchParams.get("scope"), "https://www.googleapis.com/auth/youtube.readonly");
  assert.equal(url.searchParams.get("access_type"), "offline");
  assert.equal(url.searchParams.get("code_challenge_method"), "S256");
  assert.equal(url.searchParams.get("state"), "state-123");
  assert.equal(url.searchParams.get("redirect_uri"), "http://127.0.0.1:43191/oauth2/callback");
});

test("publisher OAuth configuration accepts Google's downloaded desktop JSON", () => {
  const config = resolveClientConfig({
    env: {},
    candidateFiles: ["missing.json", "google-oauth-client.json"],
    readFile: (file) => {
      if (file === "missing.json") throw Object.assign(new Error("missing"), { code: "ENOENT" });
      return JSON.stringify({
        installed: {
          client_id: "relay-desktop.apps.googleusercontent.com",
          client_secret: "desktop-secret",
        },
      });
    },
  });

  assert.deepEqual(config, {
    clientId: "relay-desktop.apps.googleusercontent.com",
    clientSecret: "desktop-secret",
    source: "google-oauth-client.json",
  });
});

test("publisher OAuth configuration rejects a web client JSON", () => {
  const config = resolveClientConfig({
    env: {},
    candidateFiles: ["web-client.json"],
    readFile: () => JSON.stringify({
      web: {
        client_id: "wrong-client.apps.googleusercontent.com",
        client_secret: "web-secret",
      },
    }),
  });

  assert.equal(config, null);
});

test("desktop flow opens the system browser and completes through loopback", async () => {
  let openedUrl;
  const token = await startDesktopAuthorization({
    clientId: "desktop-client",
    openExternal: async (authorizationUrl) => {
      openedUrl = new URL(authorizationUrl);
      const callback = new URL(openedUrl.searchParams.get("redirect_uri"));
      callback.searchParams.set("code", "returned-code");
      callback.searchParams.set("state", openedUrl.searchParams.get("state"));
      await new Promise((resolve, reject) => {
        http.get(callback, (response) => {
          response.resume();
          response.on("end", resolve);
        }).on("error", reject);
      });
    },
    fetchImpl: async (_url, options) => {
      const body = new URLSearchParams(options.body);
      assert.equal(body.get("code"), "returned-code");
      assert.ok(body.get("code_verifier"));
      return {
        ok: true,
        json: async () => ({
          access_token: "official-access",
          refresh_token: "official-refresh",
          expires_in: 3600,
          token_type: "Bearer",
        }),
      };
    },
    timeoutMs: 2000,
  });

  assert.equal(openedUrl.hostname, "accounts.google.com");
  assert.match(openedUrl.searchParams.get("redirect_uri"), /^http:\/\/127\.0\.0\.1:\d+\/oauth2\/callback$/);
  assert.equal(token.access_token, "official-access");
});

test("loopback server ignores unrelated local requests before the callback", async () => {
  const request = (url) => new Promise((resolve, reject) => {
    http.get(url, (response) => {
      response.resume();
      response.on("end", () => resolve(response.statusCode));
    }).on("error", reject);
  });

  const token = await startDesktopAuthorization({
    clientId: "desktop-client",
    openExternal: async (authorizationUrl) => {
      const authorization = new URL(authorizationUrl);
      const callback = new URL(authorization.searchParams.get("redirect_uri"));
      assert.equal(await request(new URL("/favicon.ico", callback)), 404);
      callback.searchParams.set("code", "returned-code");
      callback.searchParams.set("state", authorization.searchParams.get("state"));
      assert.equal(await request(callback), 200);
    },
    fetchImpl: async () => ({
      ok: true,
      json: async () => ({
        access_token: "official-access",
        refresh_token: "official-refresh",
        expires_in: 3600,
      }),
    }),
    timeoutMs: 2000,
  });

  assert.equal(token.access_token, "official-access");
});

test("cancelling after the callback aborts the token exchange", async () => {
  const controller = new AbortController();
  const flow = startDesktopAuthorization({
    clientId: "desktop-client",
    signal: controller.signal,
    openExternal: async (authorizationUrl) => {
      const authorization = new URL(authorizationUrl);
      const callback = new URL(authorization.searchParams.get("redirect_uri"));
      callback.searchParams.set("code", "returned-code");
      callback.searchParams.set("state", authorization.searchParams.get("state"));
      await new Promise((resolve, reject) => {
        http.get(callback, (response) => {
          response.resume();
          response.on("end", resolve);
        }).on("error", reject);
      });
    },
    fetchImpl: async (_url, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener("abort", () => {
        const error = new Error("cancelled");
        error.name = "AbortError";
        reject(error);
      }, { once: true });
      setImmediate(() => controller.abort());
    }),
    timeoutMs: 2000,
  });

  await assert.rejects(flow, { name: "AbortError" });
});

test("desktop timeout also covers a stalled token exchange", async () => {
  const flow = startDesktopAuthorization({
    clientId: "desktop-client",
    openExternal: async (authorizationUrl) => {
      const authorization = new URL(authorizationUrl);
      const callback = new URL(authorization.searchParams.get("redirect_uri"));
      callback.searchParams.set("code", "returned-code");
      callback.searchParams.set("state", authorization.searchParams.get("state"));
      await new Promise((resolve, reject) => {
        http.get(callback, (response) => {
          response.resume();
          response.on("end", resolve);
        }).on("error", reject);
      });
    },
    fetchImpl: async (_url, options) => new Promise((_resolve, reject) => {
      options.signal.addEventListener(
        "abort",
        () => reject(options.signal.reason),
        { once: true }
      );
    }),
    timeoutMs: 50,
  });

  await assert.rejects(flow, { name: "TimeoutError" });
});

test("refresh keeps the durable refresh token when Google only rotates access", async () => {
  let requestBody;
  const refreshed = await refreshAccessToken({
    clientId: "desktop-client",
    refreshToken: "durable-refresh",
    fetchImpl: async (_url, options) => {
      requestBody = new URLSearchParams(options.body);
      return {
        ok: true,
        json: async () => ({
          access_token: "access-2",
          expires_in: 1800,
          scope: "https://www.googleapis.com/auth/youtube.readonly",
          token_type: "Bearer",
        }),
      };
    },
    now: () => 2_000_000,
  });

  assert.equal(requestBody.get("grant_type"), "refresh_token");
  assert.equal(requestBody.get("refresh_token"), "durable-refresh");
  assert.equal(refreshed.refresh_token, "durable-refresh");
  assert.equal(refreshed.access_token, "access-2");
  assert.equal(refreshed.expires_at, 3_800_000);
});

test("authorization code exchange sends the PKCE verifier and normalizes expiry", async () => {
  let request;
  const fetchImpl = async (url, options) => {
    request = { url, options };
    return {
      ok: true,
      json: async () => ({
        access_token: "access-1",
        refresh_token: "refresh-1",
        expires_in: 3600,
        scope: "https://www.googleapis.com/auth/youtube.readonly",
        token_type: "Bearer",
      }),
    };
  };

  const token = await exchangeAuthorizationCode({
    clientId: "desktop-client",
    code: "authorization-code",
    codeVerifier: "pkce-verifier",
    redirectUri: "http://127.0.0.1:43191/oauth2/callback",
    fetchImpl,
    now: () => 1_000_000,
  });

  const body = new URLSearchParams(request.options.body);
  assert.equal(request.url, "https://oauth2.googleapis.com/token");
  assert.equal(body.get("grant_type"), "authorization_code");
  assert.equal(body.get("code_verifier"), "pkce-verifier");
  assert.equal(body.get("client_secret"), null);
  assert.equal(token.expires_at, 4_600_000);
  assert.equal(token.refresh_token, "refresh-1");
});

test("loopback callback accepts only the expected path and state", () => {
  const expected = {
    redirectUri: "http://127.0.0.1:43191/oauth2/callback",
    state: "trusted-state",
  };

  assert.deepEqual(
    readAuthorizationResponse(
      "http://127.0.0.1:43191/oauth2/callback?code=google-code&state=trusted-state",
      expected
    ),
    { code: "google-code" }
  );
  assert.throws(
    () => readAuthorizationResponse(
      "http://127.0.0.1:43191/oauth2/callback?code=stolen&state=wrong-state",
      expected
    ),
    /estado de seguridad/i
  );
  assert.throws(
    () => readAuthorizationResponse(
      "http://127.0.0.1:43191/other?code=google-code&state=trusted-state",
      expected
    ),
    /callback/i
  );
});
