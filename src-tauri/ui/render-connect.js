/* ============================================================
   Relay - render-connect.js
   Pantalla 1: conexión de servicios (Spotify, YouTube Music,
   Tidal, cuentas de la copia tt). Marca estados de las tarjetas,
   env check del shell, auth/logout y el init de ambos modos.

   Dependencias por globals (scripts clásicos): $, REDUCED,
   accountStrip, state, REAL, adapter (app.js), SyncLog, modals
   (openYtSetupModal) y render-select (invalidateTtLists).
   ============================================================ */

"use strict";

const SERVICES = {
  spotify: { btn: "btnConnectSpotify", logout: "btnLogoutSpotify", card: "cardSpotify", state: "stateSpotify", chip: "chipSpotify", label: "Conectar con Spotify" },
  ytmusic: { btn: "btnConnectYouTube", logout: "btnLogoutYouTube", card: "cardYouTube", state: "stateYouTube", chip: "chipYouTube", label: "Conectar con YouTube Music" },
  tidal:   { btn: "btnConnectTidal",   logout: "btnLogoutTidal",   card: "cardTidal",   state: "stateTidal",   chip: "chipTidal",   label: "Conectar con Tidal" },
  tidalSource: { btn: "btnConnectTidalSource", logout: "btnLogoutTidalSource", card: "cardTidalSource", state: "stateTidalSource", chip: "chipTidal", label: "Conectar cuenta origen" },
  tidalTarget: { btn: "btnConnectTidalTarget", logout: "btnLogoutTidalTarget", card: "cardTidalTarget", state: "stateTidalTarget", chip: "chipTidal", label: "Conectar cuenta destino" },
  spotifySource: { btn: "btnConnectSpotifySource", logout: "btnLogoutSpotifySource", card: "cardSpotifySource", state: "stateSpotifySource", chip: "chipSpotify", label: "Conectar cuenta origen" },
  spotifyTarget: { btn: "btnConnectSpotifyTarget", logout: "btnLogoutSpotifyTarget", card: "cardSpotifyTarget", state: "stateSpotifyTarget", chip: "chipSpotify", label: "Conectar cuenta destino" },
};

const CONNECTED_LABEL = "Conectar de nuevo"; // el botón siempre permite re-autenticar

/* Servicio + cuenta para el bridge de auth (los flujos entre cuentas
   usan sesiones/caches por cuenta: tt → Tidal source/target, ss →
   Spotify source/target). */
function authAccountFor(name) {
  if (name === "tidalSource") return { service: "tidal", account: "source" };
  if (name === "tidalTarget") return { service: "tidal", account: "target" };
  if (name === "spotifySource") return { service: "spotify", account: "source" };
  if (name === "spotifyTarget") return { service: "spotify", account: "target" };
  return { service: name, account: null };
}

function refreshChips() {
  // Los pares entre dos cuentas (tt/ss) comparten el chip del servicio:
  // solo enciende si AMBAS cuentas están conectadas.
  const tidalPair = state.connected.tidalSource && state.connected.tidalTarget;
  const spotifyPair = state.connected.spotifySource && state.connected.spotifyTarget;
  $("chipTidal").classList.toggle("is-on", state.connected.tidal || tidalPair);
  $("chipSpotify").classList.toggle("is-on", state.connected.spotify || spotifyPair);
  $("chipYouTube").classList.toggle("is-on", state.connected.ytmusic);
  accountStrip.hidden = !(
    state.connected.spotify || state.connected.spotifySource || state.connected.spotifyTarget ||
    state.connected.ytmusic ||
    state.connected.tidal || state.connected.tidalSource || state.connected.tidalTarget
  );
}

/* Pinta la línea de estado de una tarjeta sin interpolar texto en
   innerHTML (los labels jamás deben poder inyectar HTML). */
function setStateLine(st, label) {
  st.textContent = "";
  const dot = document.createElement("span");
  dot.className = "state-dot";
  st.append(dot, document.createTextNode(label));
}

function markConnected(name, label) {
  const s = SERVICES[name];
  state.connected[name] = true;
  $(s.btn).textContent = CONNECTED_LABEL;
  $(s.btn).disabled = false;              // re-ejecutar OAuth siempre posible
  $(s.btn).classList.add("is-connected");
  $(s.logout).hidden = false;
  const st = $(s.state);
  st.dataset.state = "on";
  setStateLine(st, label || "Conectado");
  $(s.card).classList.add("is-connected");
  refreshChips();
  updateDock();
}

/* Configurada pero SIN sesión (p. ej. credenciales de Spotify en
   config.yml sin token): el botón queda habilitado y la tarjeta
   explica el estado, para que Conectar sea siempre el camino. */
function markConfigured(name, label) {
  const s = SERVICES[name];
  state.connected[name] = false;
  $(s.btn).textContent = s.label;
  $(s.btn).disabled = false;
  $(s.btn).classList.remove("is-connected");
  $(s.logout).hidden = true;
  const st = $(s.state);
  st.dataset.state = "warn";
  setStateLine(st, label || "Configurado, sin sesión");
  $(s.card).classList.remove("is-connected");
  refreshChips();
  updateDock();
}

function markDisconnected(name) {
  const s = SERVICES[name];
  state.connected[name] = false;
  $(s.btn).textContent = s.label;
  $(s.btn).disabled = false;
  $(s.btn).classList.remove("is-connected");
  $(s.logout).hidden = true;
  const st = $(s.state);
  st.dataset.state = "off";
  setStateLine(st, "No conectado");
  $(s.card).classList.remove("is-connected");
  refreshChips();
  updateDock();
}

/* ---------- Conexión (demo) ---------- */
function connectProvider(name) {
  const s = SERVICES[name];
  $(s.btn).disabled = true;
  $(s.btn).textContent = "Conectando...";
  const st = $(s.state);
  st.dataset.state = "busy";
  setStateLine(st, "Abriendo navegador...");
  accountStrip.hidden = false;

  setTimeout(() => markConnected(name), REDUCED ? 100 : 1300);
}

/* ---------- Conexión (real) ---------- */
let envState = null;

let envChain = Promise.resolve();
async function refreshEnv() {
  // Serializa los chequeos: dos auth/logout concurrentes no pueden
  // pisarse (un snapshot viejo no debe resucitar chips "Conectado").
  envChain = envChain
    .then(() => adapter.envCheck())
    .catch(() => null);
  envState = await envChain;
  return envState;
}

function applyEnvToConnect() {
  if (!envState) return;
  const sessionLabel = "Sesión disponible en esta ejecución";
  // Spotify: la config (client_id/secret) NO es una sesión. Con config
  // pero sin token la tarjeta queda en "Configurado, sin sesión" con el
  // botón habilitado — nunca la trampa de deshabilitar Conectar.
  if (envState.spotifyToken) markConnected("spotify", sessionLabel);
  else if (envState.spotifyOk) markConfigured("spotify", "Configurado, sin sesión");
  else markDisconnected("spotify");
  if (envState.spotifySource) markConnected("spotifySource", sessionLabel);
  else markDisconnected("spotifySource");
  if (envState.spotifyTarget) markConnected("spotifyTarget", sessionLabel);
  else markDisconnected("spotifyTarget");
  if (envState.tidalSession) markConnected("tidal", sessionLabel);
  else markDisconnected("tidal");
  if (envState.tidalSource) markConnected("tidalSource", sessionLabel);
  else markDisconnected("tidalSource");
  if (envState.tidalTarget) markConnected("tidalTarget", sessionLabel);
  else markDisconnected("tidalTarget");
  if (envState.ytmusicOk) {
    state.ytmusicMode = envState.ytmusicMode === "official" ? "official" : "legacy";
    markConnected(
      "ytmusic",
      envState.ytmusicMode === "official" ? "Conectado con Google" : "Sesión de Google activa"
    );
  } else {
    state.ytmusicMode = null;
    markDisconnected("ytmusic");
  }
  updateDock();

  // Sin diagnósticos de ingeniería en la UI: solo avisar si falta el CLI.
  const note = $("pageNote");
  note.textContent = !envState.pythonOk
    ? "No se encontró el CLI de Python del proyecto (revisa que exista la carpeta .venv)."
    : envState.ytmusicNeedsReconnect
      ? "La sesión de Google ya no se puede leer. Desconectá YouTube Music y volvé a conectarla."
      : "";
  note.style.color = "var(--text-faint)";
}

async function realAuth(name) {
  // Spotify: sin credenciales reales el OAuth no puede arrancar. El modal
  // de configuración guía al usuario (crear la app + pegar datos, sin
  // tocar archivos) y al guardar continúa el flujo automáticamente.
  if (name === "spotify" || name === "spotifySource" || name === "spotifyTarget") {
    await refreshEnv();
    if (SpotifySetup.needsSpotifySetup(envState)) {
      openSpotifySetupModal(() => realAuth(name));
      return;
    }
  }
  const s = SERVICES[name];
  $(s.btn).disabled = true;
  $(s.btn).textContent = "Conectando...";
  const st = $(s.state);
  st.dataset.state = "busy";
  setStateLine(st, "Abriendo navegador...");
  accountStrip.hidden = false;
  $("dockHint").textContent = "Completa la autorización en el navegador";

  const offLine = adapter.onAuthLine((line) => {
    $("dockHint").textContent = SyncLog.cleanLogLine(line).slice(0, 80);
  });

  // Cuentas de la copia (tt/ss): auth:start(service, {account}) para que
  // el shell abra la sesión/cache de la cuenta pedida (D7).
  const { service, account } = authAccountFor(name);
  let res = null;
  try {
    res = await adapter.authStart(service, account ? { account } : undefined);
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  } finally {
    offLine();
  }
  try {
    await refreshEnv();
  } catch {
    // El chequeo de entorno falló: dejar la UI en el estado actual.
  }
  applyEnvToConnect();

  if (res.ok && envState) {
    const ok = name === "spotify" ? envState.spotifyOk || envState.spotifyToken
      : name === "spotifySource" ? envState.spotifySource
      : name === "spotifyTarget" ? envState.spotifyTarget
      : name === "tidal" ? envState.tidalSession
      : name === "tidalSource" ? envState.tidalSource
      : name === "tidalTarget" ? envState.tidalTarget
      : envState.ytmusicOk;
    if (ok) {
      if (name === "tidalSource" || name === "tidalTarget" || name === "spotifySource" || name === "spotifyTarget") invalidateTtLists();
      markConnected(name, "Conectado");
      $("dockHint").textContent = "";
      return;
    }
  }
  // Fallo: restaurar el estado y explicar
  const detail = res.detail ? ` ${res.detail}` : "";
  $("dockHint").textContent = res.error
    ? `No se pudo conectar: ${res.error}${detail}`
    : "No se detectó la sesión. Revisa tu conexión y vuelve a intentarlo";
}

/* Cierre de sesión por servicio: revoca cuando es posible, borra la
   credencial local y vuelve a sincronizar el estado visible. */
async function logoutProvider(name) {
  if (!REAL) {
    markDisconnected(name);
    $("dockHint").textContent = "Sesión cerrada (demo)";
    return;
  }
  const { service, account } = authAccountFor(name);
  let res;
  try {
    res = await adapter.authLogout(service, account ? { account } : undefined);
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }
  if (name === "tidalSource" || name === "tidalTarget" || name === "spotifySource" || name === "spotifyTarget") invalidateTtLists();
  await refreshEnv();
  applyEnvToConnect();
  $("dockHint").textContent = res.ok
    ? (res.warning
      ? "Sesión cerrada en este equipo; Google no confirmó la revocación remota"
      : res.removed.length ? "Sesión cerrada" : "No había sesión guardada")
    : `No se pudo cerrar la sesión: ${res.error}`;
}

/* ---------- Init del modo real ---------- */
function initReal() {
  $("winMin").addEventListener("click", () => adapter.winMinimize());
  $("winMax").addEventListener("click", () => adapter.winMaximize());
  $("winClose").addEventListener("click", () => adapter.winClose());

  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => {
      // YouTube usa su flujo de conexión dedicado (login con Google en
      // webview; cookie manual y OAuth legacy como opciones avanzadas);
      // los otros servicios conservan el bridge genérico del CLI.
      if (name === "ytmusic") openYtSetupModal();
      else realAuth(name);
    });
    $(SERVICES[name].logout).addEventListener("click", () => logoutProvider(name));
  });

  $("btnSpotifySetupSave").addEventListener("click", saveSpotifySetup);
  $("btnSpotifySetupClose").addEventListener("click", closeSpotifySetupModal);
  $("spotifySetupBackdrop").addEventListener("click", closeSpotifySetupModal);
  $("btnSpotifySetupOpen").addEventListener("click", () => {
    adapter.openExternal("https://developer.spotify.com/dashboard");
  });
  $("spotifySetupPanel").addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      closeSpotifySetupModal();
      return;
    }
    trapTabFocus($("spotifySetupPanel"), event);
  });
  ["spotifyClientIdInput", "spotifyClientSecretInput", "spotifyUsernameInput"].forEach((id) => {
    $(id).addEventListener("input", (e) => {
      $("btnSpotifySetupSave").disabled = !e.target.value.trim() || spotifySetupBusy;
    });
  });

  refreshEnv()
    .then(applyEnvToConnect)
    .catch(() => {
      // El chequeo inicial falló: nada conectado hasta el próximo refresh.
      Object.keys(SERVICES).forEach((name) => markDisconnected(name));
    });
}

/* ---------- Init del modo demo ---------- */
function initDemo() {
  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => connectProvider(name));
    $(SERVICES[name].logout).addEventListener("click", () => logoutProvider(name));
  });
}
