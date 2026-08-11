/* ============================================================
   Relay - lógica de UI
   Dos modos:
   - Electron (window.relay): ejecuta el CLI real de
     spotify_to_tidal (auth OAuth, listado YT, sync en vivo).
   - Web/demo (sin window.relay): simulación local determinista
     con datos de ejemplo.
   ============================================================ */

"use strict";

const REAL = Boolean(window.relay);

/* ---------- Rutas disponibles (espejo de las capacidades del CLI) ---------- */
const ROUTES = {
  st: {
    label: "Spotify → Tidal",
    connect: ["spotify", "tidal"],
    connectSub: "Conecta Spotify y Tidal para continuar.",
    selectTitle: "Elige qué mover",
    selectSub: "Selecciona las playlists de Spotify que quieres copiar a Tidal. Los favoritos cuentan como una playlist.",
    syncSub: "Creando tus playlists en Tidal",
    step2: "Seleccionar",
  },
  yt: {
    label: "YouTube Music → Tidal",
    connect: ["ytmusic", "tidal"],
    connectSub: "Conecta YouTube Music y Tidal para continuar.",
    selectTitle: "Elige qué mover",
    selectSub: "Selecciona las playlists de YouTube Music que quieres copiar a Tidal. Tus Me gusta cuentan como una playlist.",
    syncSub: "Creando tus playlists en Tidal",
    step2: "Seleccionar",
  },
  tt: {
    label: "Tidal → Tidal",
    connect: ["tidalSource", "tidalTarget"],
    connectSub: "Conecta la cuenta origen y la cuenta destino de Tidal para continuar.",
    selectTitle: "Configura la copia",
    selectSub: "Elige qué playlist de la cuenta origen copiar a la cuenta destino. Los favoritos cuentan como una playlist.",
    syncSub: "Copiando entre cuentas Tidal",
    step2: "Configurar",
  },
};

/* ---------- Datos de ejemplo (solo modo demo) ---------- */
const PLAYLISTS_SPOTIFY = [
  { id: "fav",      name: "Favoritos",        count: 128, liked: true },
  { id: "chill",    name: "Chill Focus",      count: 84 },
  { id: "gym",      name: "Gym Rotation",     count: 57 },
  { id: "road",     name: "Road Trip 2024",   count: 112 },
  { id: "discover", name: "Discover Weekly",  count: 30 },
  { id: "latin",    name: "Latin Hits",       count: 46 },
  { id: "sunday",   name: "Sunday Morning",   count: 23 },
  { id: "coding",   name: "Coding Beats",     count: 61 },
  { id: "karaoke",  name: "Karaoke Night",    count: 39 },
];

const PLAYLISTS_YT = [
  { id: "yt-liked",    name: "Me gusta",              count: 213, liked: true },
  { id: "yt-mix1",     name: "Mix de descubrimiento", count: 50 },
  { id: "yt-mix2",     name: "Mix para el gym",       count: 61 },
  { id: "yt-road",     name: "Road Trip 2025",        count: 88 },
  { id: "yt-lofi",     name: "Lo-fi para estudiar",   count: 45 },
  { id: "yt-rock",     name: "Clásicos del rock",     count: 74 },
  { id: "yt-reggaeton",name: "Reggaetón 2025",        count: 39 },
];

const TIDAL_FAVORITES = 342; // pistas de ejemplo (demo)

const MISSING_SONGS = [
  { song: "Bzrp Music Sessions, Vol. 53", artist: "Bizarrap y Quevedo" },
  { song: "La Bachata (remix)",           artist: "Manuel Turizo" },
  { song: "TQG",                          artist: "Karol G y Shakira" },
  { song: "Monaco",                       artist: "Bad Bunny" },
];

const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Sentinel de favoritos del CLI de copia (misma string que tt-copy.js:
   el módulo define la verdad; esto es solo un respaldo por si carga
   fuera de orden). */
const TT_SOURCE_FAVORITES =
  (window.TidalCopy && window.TidalCopy.FAVORITES_SENTINEL) || "Favorites / Tracks";

/* ---------- Estado ---------- */
const state = {
  step: 1,
  route: "st",
  connected: { spotify: false, ytmusic: false, tidal: false, tidalSource: false, tidalTarget: false },
  selected: new Set(),
  stMode: "all",
  ytMode: "sync", // F2a: "sync" | "analyze" (preview sin tocar Tidal)
  shareFavorites: false, // F2b: export single-account activo
  lastJobKind: "sync", // F2b: "sync" | "favorites-export" para la pantalla 4
  ytTargetName: "", // F2c: nombre opcional de la playlist destino en Tidal
  reimportName: null, // F1a: playlist destino del reimport (null = sync normal)
  stUri: "",
  playlistName: "Mis favoritos",
  ttSource: TT_SOURCE_FAVORITES, // playlist de la cuenta origen (D7)
  ttTargetMode: "favorites", // destino tt: "favorites" | "existing" | "new"
  ttTargetName: "", // nombre de la playlist existente elegida como destino
  ttSourcePlaylists: null, // listas reales cargadas (Electron): origen y destino
  ttTargetPlaylists: null,
  ttListsLoading: false,
  ttListsError: false,
  syncTimer: null,
  syncDone: false,
  syncStarting: false,
  reviewOpen: false,
  syncElapsed: 0,
  played: false, // si la demo de sync ya se ejecutó
  cancelRequested: false, // true cuando el usuario pidió cancelar (D6)
  lastExit: null, // último payload de sync:exit (resumen + elapsed, T-13)
  lastStatus: null, // estado resuelto de la última sync (pantalla 4)
  realStats: SummaryParser.createStats(), // stats parseadas del CLI real (D4)
};

/* ---------- Referencias ---------- */
const $ = (id) => document.getElementById(id);

// El <option> de los selects tt no puede ejecutar JS: sincronizamos su
// value con la fuente de verdad de tt-copy.js (LOW: drift silencioso).
const ttFavoritesOption = $("ttFavoritesOption");
if (ttFavoritesOption) ttFavoritesOption.value = TT_SOURCE_FAVORITES;
const ttTargetFavoritesOption = $("ttTargetFavoritesOption");
if (ttTargetFavoritesOption) ttTargetFavoritesOption.value = TT_SOURCE_FAVORITES;

const screens = {
  1: document.querySelector('[data-step="1"]'),
  2: document.querySelector('[data-step="2"]'),
  3: document.querySelector('[data-step="3"]'),
  4: document.querySelector('[data-step="4"]'),
};

const stepNavs = document.querySelectorAll("[data-stepnav]");
const routeTiles = document.querySelectorAll(".route-tile");
const accountStrip = $("accountStrip");

/* ---------- Utilidades ---------- */
function fmtTime(sec) {
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return m > 0 ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

function now() {
  const d = new Date();
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
}

function playlistData() {
  return state.route === "yt" ? PLAYLISTS_YT : PLAYLISTS_SPOTIFY;
}

function selectedPlaylists() {
  return playlistData().filter((p) => state.selected.has(p.id));
}

function routeTotal() {
  if (state.route === "tt") return TIDAL_FAVORITES;
  return selectedPlaylists().reduce((sum, p) => sum + p.count, 0);
}

function selectionScope() {
  if (state.route === "tt") {
    if (REAL && state.ttSourcePlaylists) {
      // Listas reales cargadas: el conteo del ítem origen elegido se conoce.
      const sourceName = state.ttSource || TT_SOURCE_FAVORITES;
      const item = state.ttSourcePlaylists.find((p) =>
        p.isFavorites ? sourceName === TT_SOURCE_FAVORITES : p.name === sourceName
      );
      return { playlists: 1, songs: item ? item.count : 0 };
    }
    return { playlists: 1, songs: REAL ? 0 : TIDAL_FAVORITES };
  }
  if (REAL && state.route === "st") {
    if (state.stMode === "all") return { playlists: null, songs: 0 }; // "Todo": la biblioteca entera
    if (state.stMode === "favorites") return { playlists: 1, songs: 0 };
    if (state.stMode === "uri") return { playlists: 1, songs: 0 };
    if (state.stMode === "playlists") return { playlists: state.selected.size, songs: 0 };
  }
  if (REAL && state.route === "yt") {
    // Playlists reales: los ids no están en los datos demo, así que el
    // conteo sale de state.selected (fix R1 del re-review final).
    return { playlists: state.selected.size, songs: 0 };
  }
  const playlists = selectedPlaylists();
  return { playlists: playlists.length, songs: playlists.reduce((sum, p) => sum + p.count, 0) };
}

function scopeLabel(summary) {
  if (summary.playlists === null) return "Toda tu biblioteca";
  return `${summary.playlists} ${summary.playlists === 1 ? "playlist" : "playlists"}`;
}

function renderSelectionSummary() {
  const summary = selectionScope();
  let text;
  if (summary.playlists === null) {
    // Modo "Todo" (real): el alcance es la biblioteca entera; los
    // números exactos se conocen durante la sincronización.
    text = "Toda tu biblioteca · se calculará durante la sincronización";
  } else {
    const songs = summary.songs
      ? `${summary.songs.toLocaleString("es-ES")} canciones`
      : (REAL ? "se calculará durante la sincronización" : "canciones por calcular");
    text = `${summary.playlists} ${summary.playlists === 1 ? "playlist" : "playlists"} · ${songs}`;
  }
  $("selectionSummaryText").textContent = text;
  $("selectionSummary").hidden = state.route === "tt" ? false : (REAL && state.route === "st" ? false : $("selectTools").hidden && state.selected.size === 0);
}

/* URI de playlist de Spotify aceptable: spotify:playlist:<id>,
   enlace open.spotify.com/playlist/<id>, o el ID pelado (22 chars). */
function isValidSpotifyUri(uri) {
  return /^(spotify:playlist:[A-Za-z0-9]+|https?:\/\/open\.spotify\.com\/playlist\/[A-Za-z0-9]+|[A-Za-z0-9]{22})$/.test(uri);
}

function reviewScopeReady() {
  if (state.route === "tt") {
    if ($("ttSourceSelect").value === "__custom__" && !state.ttSource.trim()) return false;
    // Destino: favoritos y playlist existente no piden nombre; solo
    // "Crear playlist nueva…" (y la demo) lo exigen.
    if (REAL && state.ttTargetMode !== "new") return true;
    return Boolean(state.playlistName.trim());
  }
  if (REAL && state.route === "st") {
    if (state.stMode === "uri") return isValidSpotifyUri(state.stUri.trim());
    if (state.stMode === "playlists") return state.selected.size > 0;
    if (state.stMode === "all" || state.stMode === "favorites") return true;
    return false;
  }
  return state.selected.size > 0;
}

function openReview() {
  if (state.syncStarting || !reviewScopeReady()) return;
  const summary = selectionScope();
  const route = ROUTES[state.route];
  $("reviewRoute").textContent = route.label;
  $("reviewOrigin").textContent = state.route === "tt" ? "Cuenta origen de Tidal" : state.route === "yt" ? "YouTube Music" : "Spotify";
  $("reviewDestination").textContent = "Cuenta Tidal destino";
  $("reviewPlaylists").textContent = scopeLabel(summary);
  $("reviewSongs").textContent = summary.songs ? `${summary.songs.toLocaleString("es-ES")} canciones` : "Se calculará durante la sincronización";
  $("reviewTargetRow").hidden = state.route !== "tt";
  $("reviewTarget").textContent = ttTargetLabel();
  $("reviewBackdrop").hidden = false;
  $("reviewPanel").hidden = false;
  $("reviewPanel").setAttribute("tabindex", "-1");
  $("reviewPanel").focus();
  state.reviewOpen = true;
}

function closeReview() {
  $("reviewPanel").hidden = true;
  $("reviewBackdrop").hidden = true;
  state.reviewOpen = false;
  $("btnNext").focus();
}

function confirmReview() {
  if (state.syncStarting || !state.reviewOpen || !reviewScopeReady()) return;
  state.syncStarting = true;
  closeReview();
  goTo(3);
  startSync();
  state.syncStarting = false;
}

function setResultState(status, summary) {
  const labels = {
    completed: "Completada",
    "completed-with-issues": "Completada con incidencias",
    cancelled: "Cancelada",
    failed: "Fallida",
  };
  $("resultStatus").textContent = `Estado: ${labels[status] || "Pendiente"}`;
  $("resultStatus").dataset.status = status;
  $("resultTitle").textContent = labels[status] || "Resultados";
  $("resultSummary").textContent = summary;
}

/* ---------- Ruta ---------- */
function selectRoute(route) {
  if (!ROUTES[route]) return;
  state.route = route;

  routeTiles.forEach((tile) => {
    const on = tile.dataset.route === route;
    tile.classList.toggle("is-selected", on);
    tile.setAttribute("aria-checked", String(on));
  });

  // Ruta tt (Tidal → Tidal): dos cuentas Tidal (origen/destino);
  // st/yt: la tarjeta Tidal única para .session.yml.
  const isTt = route === "tt";
  const show = (id, on) => ($(id).hidden = !on);
  show("cardSpotify", route === "st");
  show("cardYouTube", route === "yt");
  show("cardTidal", !isTt);
  show("cardTidalSource", isTt);
  show("cardTidalTarget", isTt);

  $("chipSpotify").hidden = route !== "st";
  $("chipYouTube").hidden = route !== "yt";

  $("connectGrid").classList.toggle("connect-grid--single", route === "tt");
  $("connectSub").textContent = ROUTES[route].connectSub;
  $("stepperLabel2").textContent = ROUTES[route].step2;

  updateDock();
}

/* ---------- Navegación entre pasos ---------- */
function goTo(step) {
  state.step = step;
  Object.entries(screens).forEach(([n, el]) => {
    el.hidden = n !== String(step);
    el.classList.toggle("is-active", n === String(step));
  });
  stepNavs.forEach((li) => {
    const n = Number(li.dataset.stepnav);
    li.classList.toggle("is-active", n === step);
    li.classList.toggle("is-done", n < step);
    const btn = li.querySelector(".stepper__btn");
    // Solo los pasos anteriores son navegables — y nunca durante la sync.
    if (btn) btn.disabled = n >= step || step === 3;
    if (n === step) li.setAttribute("aria-current", "step");
    else li.removeAttribute("aria-current");
  });

  if (step !== 2 && state.reviewOpen) closeReview();
  if (step === 1) selectRoute(state.route);
  if (step === 2) renderSelect();
  if (step === 4) renderResults();
  updateDock();

  // Gestión de foco (a11y): el título del paso recibe el foco al cambiar.
  const heading = screens[step].querySelector("h1");
  if (heading) {
    heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: true });
  }
}

function needConnected() {
  return ROUTES[state.route].connect.every((s) => state.connected[s]);
}

function updateDock() {
  renderSelectionSummary();
  const back = $("btnBack");
  const next = $("btnNext");
  const hint = $("dockHint");
  // F2a: el preview (analyze) solo vive en la pantalla de selección.
  const analyzeBtn = $("btnAnalyze");
  if (analyzeBtn) analyzeBtn.hidden = state.step !== 2;

  if (state.step === 1) {
    back.hidden = true;
    next.hidden = false;
    next.textContent = "Continuar";
    next.disabled = !needConnected();
    hint.textContent = needConnected() ? "Todo listo para continuar" : "Conecta las cuentas para continuar";
  } else if (state.step === 2) {
    back.hidden = false;
    next.hidden = false;
    next.textContent = "Continuar";
    if (state.route === "tt") {
      // Origen: sentinel de favoritos por defecto; si eligió "Otra
      // playlist…" debe escribir el nombre para poder continuar.
      // Destino: solo el modo "Crear playlist nueva…" (y la demo)
      // requiere nombre; favoritos/playlist existente no (F2).
      const customActive = $("ttSourceSelect").value === "__custom__";
      const needName = !REAL || state.ttTargetMode === "new";
      const noName = needName && !state.playlistName.trim();
      const noSource = customActive && !state.ttSource.trim();
      next.disabled = noSource || noName;
      hint.textContent = noSource
        ? "Escribe el nombre de la playlist en la cuenta origen"
        : noName
          ? "Escribe un nombre para la playlist en la cuenta destino"
          : customActive
            ? "La playlist se copia con su nombre a la cuenta destino"
            : "La playlist se crea o actualiza en la cuenta destino en cada sincronización";
    } else if (state.route === "st" && REAL) {
      const uriMode = state.stMode === "uri";
      const uriOk = isValidSpotifyUri(state.stUri.trim());
      const uriError = $("stUriError");
      uriError.hidden = !(uriMode && state.stUri.trim() && !uriOk);
      next.disabled = uriMode && !uriOk;
      hint.textContent = uriMode
        ? (state.stUri.trim() && !uriOk ? "Revisa el enlace: debe ser una playlist de Spotify" : "Pega el enlace o el ID de una playlist")
        : state.stMode === "favorites"
          ? "Se sincronizarán tus favoritos"
          : "Se sincronizarán playlists y favoritos";
    } else {
      next.disabled = state.selected.size === 0;
      hint.textContent = state.selected.size
        ? `${state.selected.size} playlists seleccionadas`
        : "Elige al menos una playlist";
      // F2a: el preview (analyze) solo aplica a la ruta yt real.
      if (analyzeBtn) {
        analyzeBtn.hidden = !(REAL && state.route === "yt");
        analyzeBtn.disabled = state.selected.size === 0;
      }
    }
  } else if (state.step === 3) {
    // Durante la sync no hay "Volver" destructivo: la pantalla tiene su
    // propio Cancelar, que conserva los resultados parciales (D6).
    back.hidden = true;
    next.hidden = true;
    hint.textContent = "";
  } else {
    back.hidden = true;
    next.hidden = false;
    next.textContent = "Nueva sincronización";
    next.disabled = false;
    hint.textContent = "";
  }
}

/* ---------- Conexión (demo) ---------- */
const SERVICES = {
  spotify: { btn: "btnConnectSpotify", logout: "btnLogoutSpotify", card: "cardSpotify", state: "stateSpotify", chip: "chipSpotify", label: "Conectar con Spotify" },
  ytmusic: { btn: "btnConnectYouTube", logout: "btnLogoutYouTube", card: "cardYouTube", state: "stateYouTube", chip: "chipYouTube", label: "Conectar con YouTube Music" },
  tidal:   { btn: "btnConnectTidal",   logout: "btnLogoutTidal",   card: "cardTidal",   state: "stateTidal",   chip: "chipTidal",   label: "Conectar con Tidal" },
  tidalSource: { btn: "btnConnectTidalSource", logout: "btnLogoutTidalSource", card: "cardTidalSource", state: "stateTidalSource", chip: "chipTidal", label: "Conectar cuenta origen" },
  tidalTarget: { btn: "btnConnectTidalTarget", logout: "btnLogoutTidalTarget", card: "cardTidalTarget", state: "stateTidalTarget", chip: "chipTidal", label: "Conectar cuenta destino" },
};

const CONNECTED_LABEL = "Conectar de nuevo"; // el botón siempre permite re-autenticar

function refreshChips() {
  // La ruta tt comparte el chip Tidal: solo enciende si AMBAS cuentas
  // de la copia están conectadas; st/yt usan la sesión única.
  const tt = state.connected.tidalSource && state.connected.tidalTarget;
  $("chipTidal").classList.toggle("is-on", state.connected.tidal || tt);
  $("chipSpotify").classList.toggle("is-on", state.connected.spotify);
  $("chipYouTube").classList.toggle("is-on", state.connected.ytmusic);
  accountStrip.hidden = !(
    state.connected.spotify || state.connected.ytmusic ||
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

/* ---------- Conexión (real, Electron) ---------- */
let envState = null;
let currentExitHandler = null; // handleSyncExit del sync en curso (para fallbacks)
let cancelFallbackTimer = null; // timer de seguridad de la cancelación
let ytListInFlight = false; // evita dobles listados concurrentes (doble click)

let envChain = Promise.resolve();
async function refreshEnv() {
  // Serializa los chequeos: dos auth/logout concurrentes no pueden
  // pisarse (un snapshot viejo no debe resucitar chips "Conectado").
  envChain = envChain
    .then(() => window.relay.envCheck())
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
  if (envState.tidalSession) markConnected("tidal", sessionLabel);
  else markDisconnected("tidal");
  if (envState.tidalSource) markConnected("tidalSource", sessionLabel);
  else markDisconnected("tidalSource");
  if (envState.tidalTarget) markConnected("tidalTarget", sessionLabel);
  else markDisconnected("tidalTarget");
  if (envState.ytmusicOk) {
    markConnected(
      "ytmusic",
      envState.ytmusicMode === "official" ? "Conectado con Google" : "Conexión manual"
    );
  }
  else markDisconnected("ytmusic");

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
  const s = SERVICES[name];
  $(s.btn).disabled = true;
  $(s.btn).textContent = "Conectando...";
  const st = $(s.state);
  st.dataset.state = "busy";
  setStateLine(st, "Abriendo navegador...");
  accountStrip.hidden = false;
  $("dockHint").textContent = "Completa la autorización en el navegador";

  const offLine = window.relay.onAuthLine((line) => {
    $("dockHint").textContent = cleanLogLine(line).slice(0, 80);
  });

  // Cuentas de la copia (tt): auth:start("tidal", {account}) para que
  // main.js abra .session_source.yml / .session_target.yml (D7).
  const account = name === "tidalSource" ? "source" : name === "tidalTarget" ? "target" : null;
  let res = null;
  try {
    res = await window.relay.authStart(account ? "tidal" : name, account ? { account } : undefined);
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
      : name === "tidal" ? envState.tidalSession
      : name === "tidalSource" ? envState.tidalSource
      : name === "tidalTarget" ? envState.tidalTarget
      : envState.ytmusicOk;
    if (ok) {
      if (name === "tidalSource" || name === "tidalTarget") invalidateTtLists();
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
  const account = name === "tidalSource" ? "source" : name === "tidalTarget" ? "target" : null;
  const service = account ? "tidal" : name;
  let res;
  try {
    res = await window.relay.authLogout(service, account ? { account } : undefined);
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }
  if (name === "tidalSource" || name === "tidalTarget") invalidateTtLists();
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
  $("winMin").addEventListener("click", () => window.relay.winMinimize());
  $("winMax").addEventListener("click", () => window.relay.winMaximize());
  $("winClose").addEventListener("click", () => window.relay.winClose());

  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => {
      // YouTube usa su flujo OAuth Desktop dedicado; los otros servicios
      // conservan el bridge genérico de autenticación del CLI.
      if (name === "ytmusic") openYtSetupModal();
      else realAuth(name);
    });
    $(SERVICES[name].logout).addEventListener("click", () => logoutProvider(name));
  });

  refreshEnv()
    .then(applyEnvToConnect)
    .catch(() => {
      // El chequeo inicial falló: nada conectado hasta el próximo refresh.
      Object.keys(SERVICES).forEach((name) => markDisconnected(name));
    });
}

/* ---------- Conexión (demo) ---------- */
if (!REAL) {
  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => connectProvider(name));
    $(SERVICES[name].logout).addEventListener("click", () => logoutProvider(name));
  });
}

/* ---------- Pantalla 2: selección / configuración ---------- */
function renderSelect() {
  $("selectTitle").textContent = ROUTES[state.route].selectTitle;
  $("selectSub").textContent = ROUTES[state.route].selectSub;
  $("stepperLabel2").textContent = ROUTES[state.route].step2;

  const isTt = state.route === "tt";
  $("nameBlock").hidden = !isTt;
  $("realSpotifyBlock").hidden = !(REAL && state.route === "st");
  // F2b: el export single-account vive en la ruta tt real (usa .session.yml).
  $("shareFavoritesBlock").hidden = !(REAL && isTt);
  // F2c: el nombre opcional de destino vive en la ruta yt real.
  $("ytNameBlock").hidden = !(REAL && state.route === "yt");
  // El selector de playlists de Spotify (F1b) aparece solo en el modo
  // "Elegir playlists" de la ruta st; yt lo usa siempre.
  $("selectTools").hidden =
    isTt || (REAL && state.route === "st" && state.stMode !== "playlists");

  if (isTt) {
    renderTtSelects();
    updateDock();
    return;
  }

  if (REAL && state.route === "yt") {
    loadYtPlaylists();
    return;
  }

  if (REAL && state.route === "st" && state.stMode === "playlists") {
    loadSpotifyPlaylists();
    return;
  }

  if (!REAL && !state.played) loadPlaylists();
}

/* ---------- Ruta tt: listas reales de Tidal (Electron) ---------- */

/* Etiqueta legible del destino elegido (tt): favoritos, playlist existente
   o el nombre nuevo escrito por el usuario. */
function ttTargetLabel() {
  if (REAL && state.ttTargetMode === "existing") {
    return state.ttTargetName || "Mis favoritos";
  }
  if (REAL && state.ttTargetMode === "new") {
    return state.playlistName || "Mis favoritos";
  }
  if (REAL) return "Mis favoritos";
  return state.playlistName || "Mis favoritos";
}

/* ¿Existe un <option> con ese value en el select? (los nombres de playlist
   pueden contener comillas: nada de selectores CSS interpolados). */
function ttSelectHasOption(select, value) {
  for (const opt of select.options) {
    if (opt.value === value) return true;
  }
  return false;
}

/* Value del select destino según el estado (favoritos por defecto). */
function ttTargetSelectValue() {
  if (state.ttTargetMode === "new") return "__new__";
  if (state.ttTargetMode === "existing" && state.ttTargetName) {
    return state.ttTargetName;
  }
  return TT_SOURCE_FAVORITES;
}

/* Hint del bloque destino según el modo elegido. */
function updateTtTargetHint() {
  const hint = $("ttTargetHint");
  if (!hint) return;
  hint.textContent =
    state.ttTargetMode === "favorites"
      ? "Se crea o actualiza en la cuenta destino en cada sincronización."
      : state.ttTargetMode === "existing"
        ? "Se actualiza en cada sincronización."
        : "Se creará una playlist nueva con ese nombre en la cuenta destino.";
}

/* Restaura la selección de origen del usuario tras repoblar el select: una
   playlist de la lista se marca directamente; cualquier otro nombre va al
   modo "Otra playlist…" (manual). */
function restoreTtSourceSelection() {
  const sel = $("ttSourceSelect");
  const custom = $("ttSourceCustom");
  if (state.ttSource && state.ttSource !== TT_SOURCE_FAVORITES) {
    if (ttSelectHasOption(sel, state.ttSource)) {
      sel.value = state.ttSource;
      custom.value = "";
      custom.hidden = true;
      return;
    }
    sel.value = "__custom__";
    custom.value = state.ttSource;
    custom.hidden = false;
    return;
  }
  sel.value = TT_SOURCE_FAVORITES;
  custom.value = "";
  custom.hidden = true;
}

/* Render del paso 2 de la ruta tt. Demo: igual que antes (select estático de
   origen + input de nombre). Electron: selects de origen/destino reales con
   las listas cargadas; sin listas se cargan (o se muestra el error). */
function renderTtSelects() {
  $("ttSourceBlock").hidden = false;
  const sel = $("ttSourceSelect");
  const custom = $("ttSourceCustom");
  if (!REAL) {
    $("ttTargetBlock").hidden = true;
    $("nameBlock").hidden = false;
    $("nameHint").textContent =
      `Se copiarán ${TIDAL_FAVORITES} favoritos. La playlist se crea o actualiza en cada sincronización.`;
    if (state.ttSource && state.ttSource !== TT_SOURCE_FAVORITES) {
      sel.value = "__custom__";
      custom.value = state.ttSource;
      custom.hidden = false;
    } else {
      sel.value = TT_SOURCE_FAVORITES;
      custom.value = "";
      custom.hidden = true;
    }
    return;
  }

  $("ttTargetBlock").hidden = false;
  $("nameBlock").hidden = state.ttTargetMode !== "new";
  $("nameHint").textContent =
    "La playlist se crea nueva en la cuenta destino al sincronizar.";
  updateTtTargetHint();
  if (!state.ttSourcePlaylists || !state.ttTargetPlaylists) {
    // Sin listas aún: restaurar solo lo posible y disparar la carga.
    const tgtVal = ttTargetSelectValue();
    $("ttTargetSelect").value = ttSelectHasOption($("ttTargetSelect"), tgtVal)
      ? tgtVal
      : TT_SOURCE_FAVORITES;
    if (!state.ttListsError) loadTidalLists();
    return;
  }
  populateTtSelects();
  restoreTtSourceSelection();
  $("ttTargetSelect").value = ttTargetSelectValue();
  updateTtTargetHint();
}

/* Rellena los selects de origen/destino con las listas reales de ambas
   cuentas (favoritos primero, luego playlists, luego la opción manual). */
function populateTtSelects() {
  const src = $("ttSourceSelect");
  const tgt = $("ttTargetSelect");
  const srcFav = state.ttSourcePlaylists.find((p) => p.isFavorites);

  src.innerHTML = "";
  const favOpt = document.createElement("option");
  favOpt.value = TT_SOURCE_FAVORITES;
  favOpt.textContent = srcFav
    ? `Mis favoritos (${srcFav.count.toLocaleString("es-ES")} canciones)`
    : "Mis favoritos";
  src.appendChild(favOpt);
  state.ttSourcePlaylists.forEach((p) => {
    if (p.isFavorites) return;
    const opt = document.createElement("option");
    opt.value = p.name;
    opt.textContent = p.name;
    src.appendChild(opt);
  });
  const customOpt = document.createElement("option");
  customOpt.value = "__custom__";
  customOpt.textContent = "Otra playlist…";
  src.appendChild(customOpt);

  tgt.innerHTML = "";
  const favOptT = document.createElement("option");
  favOptT.value = TT_SOURCE_FAVORITES;
  favOptT.textContent = "Mis favoritos";
  tgt.appendChild(favOptT);
  state.ttTargetPlaylists.forEach((p) => {
    if (p.isFavorites) return;
    const opt = document.createElement("option");
    opt.value = p.name;
    opt.textContent = p.name;
    tgt.appendChild(opt);
  });
  const newOpt = document.createElement("option");
  newOpt.value = "__new__";
  newOpt.textContent = "Crear playlist nueva…";
  tgt.appendChild(newOpt);
}

/* Invalida la caché de listas tt: la próxima visita a la pantalla 2
   (o un loadTidalLists(force)) relee las playlists reales. Sin esto una
   playlist creada o renombrada en la cuenta destino no aparecería en el
   select hasta reiniciar la app. */
function invalidateTtLists() {
  state.ttSourcePlaylists = null;
  state.ttTargetPlaylists = null;
}

/* Carga en paralelo las playlists reales de las dos cuentas de la copia.
   Al terminar puebla los selects; en error muestra la línea de reintento.
   Con force=true ignora la caché (botón "Actualizar listas"). */
async function loadTidalLists(force) {
  if (state.ttListsLoading) return;
  if (force) invalidateTtLists();
  if (state.ttSourcePlaylists && state.ttTargetPlaylists) return;
  state.ttListsLoading = true;
  state.ttListsError = false;
  const errEl = $("ttListsError");
  errEl.hidden = true;
  try {
    const [src, tgt] = await Promise.all([
      window.relay.listTidalPlaylists("source"),
      window.relay.listTidalPlaylists("target"),
    ]);
    if (!src.ok) throw new Error(src.error || "no se pudo listar la cuenta origen");
    if (!tgt.ok) throw new Error(tgt.error || "no se pudo listar la cuenta destino");
    state.ttSourcePlaylists = src.items;
    state.ttTargetPlaylists = tgt.items;
    populateTtSelects();
    restoreTtSourceSelection();
    $("ttTargetSelect").value = ttTargetSelectValue();
    updateTtTargetHint();
  } catch (e) {
    state.ttListsError = true;
    errEl.hidden = false;
    $("ttListsErrorText").textContent =
      (e && e.message)
        ? `No se pudieron cargar tus playlists de Tidal: ${e.message}`
        : "No se pudieron cargar tus playlists de Tidal. Revisa la conexión de las cuentas o vuelve a conectarlas.";
  } finally {
    state.ttListsLoading = false;
    updateDock();
  }
}

/* Lista real de YouTube Music */
/* Lista real de playlists de Spotify (ruta st, modo "Elegir playlists",
   F1b): espejo de loadYtPlaylists pero sin la pseudo-playlist de favoritos
   (los liked songs de Spotify se sincronizan aparte). */
async function loadSpotifyPlaylists() {
  const skeleton = $("playlistSkeleton");
  const list = $("playlistList");
  const actions = $("selectActions");
  const error = $("playlistError");
  const empty = $("playlistEmpty");
  skeleton.hidden = false;
  list.hidden = true;
  actions.hidden = true;
  error.hidden = true;
  empty.hidden = true;

  let res;
  try {
    res = await window.relay.listSpotify();
  } catch {
    skeleton.hidden = true;
    error.hidden = false;
    $("selectSub").textContent = "No se pudieron cargar tus playlists de Spotify. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    return;
  }
  skeleton.hidden = true;
  if (!res.ok) {
    error.hidden = false;
    $("selectSub").textContent = "No se pudieron cargar tus playlists de Spotify. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    return;
  }

  if (res.items.length === 0) {
    empty.hidden = false;
    state.selected = new Set();
    updateDock();
    return;
  }

  list.hidden = false;
  actions.hidden = false;
  list.innerHTML = "";
  state.selected = new Set();

  res.items.forEach((p) => {
    const li = document.createElement("li");
    li.className = "playlist-item";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.id = "pl-" + p.id;
    cb.checked = res.items.length <= 8;
    if (cb.checked) state.selected.add(p.id);

    const label = document.createElement("label");
    label.htmlFor = cb.id;
    label.className = "playlist-item__name";
    label.textContent = p.name;

    const count = document.createElement("span");
    count.className = "playlist-item__count";
    count.textContent = `${p.count} canciones`;

    li.append(cb, label, count);
    li.addEventListener("click", (e) => {
      if (e.target === cb) return;
      cb.checked = !cb.checked;
      togglePlaylist(cb);
    });
    cb.addEventListener("change", () => togglePlaylist(cb));
    list.appendChild(li);
  });

  updateDock();
}

async function loadYtPlaylists() {
  if (ytListInFlight) return;
  ytListInFlight = true;
  const skeleton = $("playlistSkeleton");
  const list = $("playlistList");
  const actions = $("selectActions");
  const error = $("playlistError");
  const empty = $("playlistEmpty");
  skeleton.hidden = false;
  list.hidden = true;
  actions.hidden = true;
  error.hidden = true;
  empty.hidden = true;

  let res;
  try {
    res = await window.relay.listYtmusic();
  } catch {
    skeleton.hidden = true;
    error.hidden = false;
    $("selectSub").textContent = "No se pudieron cargar tus playlists de YouTube Music. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    ytListInFlight = false;
    return;
  }
  ytListInFlight = false;
  skeleton.hidden = true;
  if (!res.ok) {
    error.hidden = false;
    $("selectSub").textContent = "No se pudieron cargar tus playlists de YouTube Music. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    return;
  }

  if (res.items.length === 0) {
    empty.hidden = false;
    state.selected = new Set();
    updateDock();
    return;
  }

  list.hidden = false;
  actions.hidden = false;
  list.innerHTML = "";
  state.selected = new Set();

  res.items.forEach((p) => {
    const li = document.createElement("li");
    li.className = "playlist-item" + (p.liked ? " is-favorite" : "");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.id = "pl-" + p.id;
    cb.checked = p.liked || res.items.length <= 8;
    if (cb.checked) state.selected.add(p.id);

    const label = document.createElement("label");
    label.htmlFor = cb.id;
    label.className = "playlist-item__name";
    label.textContent = p.liked ? "Me gusta" : p.name;

    if (p.liked) {
      const star = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      star.setAttribute("width", "12");
      star.setAttribute("height", "12");
      star.setAttribute("viewBox", "0 0 12 12");
      star.setAttribute("aria-hidden", "true");
      star.setAttribute("class", "playlist-item__star");
      star.innerHTML =
        '<path d="M6 1l1.5 3.1 3.4.4-2.5 2.3.7 3.3L6 8.6 2.9 10.1l.7-3.3L1.1 4.5l3.4-.4z" fill="currentColor"/>';
      label.prepend(star);
    }

    const count = document.createElement("span");
    count.className = "playlist-item__count";
    count.textContent = `${p.count} canciones`;

    li.append(cb, label, count);
    li.addEventListener("click", (e) => {
      if (e.target === cb) return;
      cb.checked = !cb.checked;
      togglePlaylist(cb);
    });
    cb.addEventListener("change", () => togglePlaylist(cb));
    list.appendChild(li);
  });

  updateDock();
}

/* Lista demo */
function loadPlaylists() {
  state.played = true;
  const skeleton = $("playlistSkeleton");
  const list = $("playlistList");
  const actions = $("selectActions");
  const error = $("playlistError");
  const empty = $("playlistEmpty");

  setTimeout(() => {
    skeleton.hidden = true;
    error.hidden = true;
    empty.hidden = true;
    list.hidden = false;
    actions.hidden = false;

    list.innerHTML = "";
    playlistData().forEach((p) => {
      const li = document.createElement("li");
      li.className = "playlist-item" + (p.liked ? " is-favorite" : "");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.id = "pl-" + p.id;
      cb.checked = true;
      state.selected.add(p.id);

      const label = document.createElement("label");
      label.htmlFor = cb.id;
      label.className = "playlist-item__name";
      label.textContent = p.name;

      const count = document.createElement("span");
      count.className = "playlist-item__count";
      count.textContent = `${p.count} canciones`;

      if (p.liked) {
        const star = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        star.setAttribute("width", "12");
        star.setAttribute("height", "12");
        star.setAttribute("viewBox", "0 0 12 12");
        star.setAttribute("aria-hidden", "true");
        star.setAttribute("class", "playlist-item__star");
        star.innerHTML =
          '<path d="M6 1l1.5 3.1 3.4.4-2.5 2.3.7 3.3L6 8.6 2.9 10.1l.7-3.3L1.1 4.5l3.4-.4z" fill="currentColor"/>';
        label.prepend(star);
      }

      li.append(cb, label, count);
      li.addEventListener("click", (e) => {
        if (e.target === cb) return;
        cb.checked = !cb.checked;
        togglePlaylist(cb);
      });
      cb.addEventListener("change", () => togglePlaylist(cb));
      list.appendChild(li);
    });

    updateDock();
  }, REDUCED ? 100 : 900);
}

function togglePlaylist(cb) {
  const id = cb.id.replace("pl-", "");
  if (cb.checked) state.selected.add(id);
  else state.selected.delete(id);
  updateDock();
}

$("btnSelectAll").addEventListener("click", () => {
  document.querySelectorAll("#playlistList input[type=checkbox]").forEach((cb) => {
    cb.checked = true;
    state.selected.add(cb.id.replace("pl-", ""));
  });
  updateDock();
});

$("btnSelectNone").addEventListener("click", () => {
  document.querySelectorAll("#playlistList input[type=checkbox]").forEach((cb) => {
    cb.checked = false;
    state.selected.delete(cb.id.replace("pl-", ""));
  });
  updateDock();
});

$("btnRetryPlaylists").addEventListener("click", () => {
  if (REAL && state.route === "yt") loadYtPlaylists();
  else if (REAL && state.route === "st" && state.stMode === "playlists") {
    loadSpotifyPlaylists();
  }
});

$("playlistName").addEventListener("input", (e) => {
  state.playlistName = e.target.value.trim();
  updateDock();
});

/* Origen de la copia (tt): sentinel de favoritos por defecto (D7), una
   playlist real de la lista cargada, u otra playlist nombrada (manual). */
$("ttSourceSelect").addEventListener("change", (e) => {
  const v = e.target.value;
  const custom = $("ttSourceCustom");
  custom.hidden = v !== "__custom__";
  if (v === "__custom__") {
    state.ttSource = custom.value.trim();
  } else {
    state.ttSource = v; // sentinel (favoritos) o nombre de playlist real
    custom.value = "";
  }
  updateDock();
});

$("ttSourceCustom").addEventListener("input", (e) => {
  state.ttSource = e.target.value.trim();
  updateDock();
});

/* Destino de la copia (tt): favoritos (default), playlist existente de la
   lista real, o "Crear playlist nueva…" que revela el input de nombre. */
$("ttTargetSelect").addEventListener("change", (e) => {
  const v = e.target.value;
  if (v === "__new__") {
    state.ttTargetMode = "new";
    state.ttTargetName = "";
  } else if (v === TT_SOURCE_FAVORITES) {
    state.ttTargetMode = "favorites";
    state.ttTargetName = "";
  } else {
    state.ttTargetMode = "existing";
    state.ttTargetName = v;
  }
  $("nameBlock").hidden = !(REAL && state.ttTargetMode === "new");
  updateTtTargetHint();
  updateDock();
});

/* Reintento de la carga de listas tt tras un error (Electron). */
$("btnRetryTtLists").addEventListener("click", () => {
  if (REAL && state.route === "tt") loadTidalLists(true);
});

/* Refresco manual de las listas tt (Electron): una playlist creada o
   renombrada en la cuenta destino se ve sin reiniciar la app. */
$("btnRefreshTtLists").addEventListener("click", () => {
  if (!REAL || state.route !== "tt" || state.ttListsLoading) return;
  const btn = $("btnRefreshTtLists");
  const prev = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Actualizando…";
  loadTidalLists(true).then(() => {
    btn.disabled = false;
    btn.textContent = prev;
  });
});

/* Modos de sync de Spotify (real) */
document.querySelectorAll('input[name="stMode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.stMode = radio.value;
    $("stUriInput").hidden = radio.value !== "uri";
    $("stUriHint").hidden = radio.value !== "uri";
    if (radio.value === "playlists") {
      $("selectTools").hidden = false;
      loadSpotifyPlaylists();
    } else {
      $("selectTools").hidden = true;
    }
    updateDock();
  });
});

$("stUriInput").addEventListener("input", (e) => {
  state.stUri = e.target.value.trim();
  updateDock();
});

/* ---------- Pantalla 3: sincronización ---------- */
const RING_C = 490.1; // 2 * PI * 78

function addLog(msg, kind) {
  const log = $("syncLog");
  const line = document.createElement("div");
  line.className = "log__line" + (kind ? " log__line--" + kind : "");
  const t = document.createElement("span");
  t.className = "log__t";
  t.textContent = now();
  const m = document.createElement("span");
  m.className = "log__m";
  m.textContent = msg;
  line.append(t, m);
  log.appendChild(line);
  // Registro acotado: una sync muy verbosa no debe crecer el DOM sin límite.
  while (log.children.length > 500) log.removeChild(log.firstChild);
  if (!log.hidden) log.scrollTop = log.scrollHeight;
}

/* Limpieza de líneas del CLI real */
function cleanLogLine(line) {
  return line.replace(/^\s*((INFO|WARNING|ERROR|DEBUG):[^:]+:)\s*/, "").trim();
}

function updateTidalGuardStatus(line) {
  const guard = $("tidalGuard");
  const label = $("tidalGuardText");
  if (/^Tidal request guard:/i.test(line)) {
    guard.hidden = false;
    guard.dataset.state = "active";
    label.textContent = "Protección adaptativa de Tidal activa";
    return;
  }
  if (/Tidal rate limit:|Too many requests/i.test(line)) {
    guard.hidden = false;
    guard.dataset.state = "cooldown";
    label.textContent = "Tidal pidió una pausa · ajustando velocidad automáticamente";
    return;
  }
  if (/Transient Tidal error:/i.test(line)) {
    guard.hidden = false;
    guard.dataset.state = "cooldown";
    label.textContent = "Conexión inestable · reintentando sin perder el progreso";
    return;
  }
  const summary = line.match(
    /^Tidal request summary:\s*(\d+) requests,\s*(\d+) rate limits,\s*final\s*([\d.]+) req\/s/i
  );
  if (summary) {
    guard.hidden = false;
    // The summary is terminal: historical pauses should not leave the UI
    // pulsing as if a cooldown were still in progress.
    guard.dataset.state = "active";
    label.textContent = Number(summary[2]) > 0
      ? `Protección Tidal · ${summary[1]} solicitudes · ${summary[2]} pausas · ${summary[3]}/s final`
      : `Protección Tidal · ${summary[1]} solicitudes · sin límites detectados`;
  }
}

/* Registro colapsable (progressive disclosure): oculto por defecto;
   se expande a petición o automáticamente al fallar la sincronización. */
function setLogExpanded(open) {
  const show = Boolean(open);
  $("syncLog").hidden = !show;
  $("logToggleLabel").textContent = show ? "Ocultar registro" : "Ver registro";
  $("btnLogToggle").setAttribute("aria-expanded", String(show));
  if (show) $("syncLog").scrollTop = $("syncLog").scrollHeight;
}

$("btnLogToggle").addEventListener("click", () => {
  setLogExpanded($("syncLog").hidden);
});

/* El parseo vive en summary-parser.js (module puro, verificable con
   node): SUMMARY <json> primero, regex legacy como fallback (D4/REQ-101). */
function updateRealStats() {
  const s = state.realStats;
  if (!s.total) return;
  const pct = SummaryParser.progressPct(s);
  $("ringPct").textContent = pct + "%";
  $("ringCount").textContent = `${s.matched} / ${s.total} pistas`;
  $("ringBar").style.strokeDashoffset = String(
    Math.max(0, Math.min(RING_C, RING_C * (1 - s.matched / s.total)))
  );
  $("statMatched").textContent = String(s.matched);
  $("statMissing").textContent = String(s.not_found);
  $("statRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "—";
}

/* Sync real (Electron) */
async function startSyncReal(route) {
  // Un timer de cancelación viejo no debe disparar sobre la sync nueva.
  if (cancelFallbackTimer) {
    clearTimeout(cancelFallbackTimer);
    cancelFallbackTimer = null;
  }
  state.realStats = SummaryParser.createStats();
  state.cancelRequested = false;

  // Modos one-shot: capturarlos ANTES de resetear el estado (los botones
  // los setean y esta función los consume para armar options).
  const reimportName = state.reimportName;
  const analyzeMode = state.ytMode === "analyze";
  const ytMode = state.ytMode; // G1: capturar el modo YT (string) antes del reset
  const shareFavorites = state.shareFavorites;
  state.reimportName = null;
  if (analyzeMode) state.ytMode = "sync";
  state.shareFavorites = false;
  state.lastJobKind = shareFavorites
    ? "favorites-export"
    : analyzeMode
      ? "analyze"
      : "sync";

  $("btnCancelSync").hidden = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "En vivo";
  $("ringCount").textContent = "preparando la sincronización";
  $("ringBar").style.strokeDashoffset = String(RING_C * 0.63);
  $("ring").classList.add("is-live");
  $("ring").classList.remove("is-warn");
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statRate").textContent = "—";
  $("tidalGuard").hidden = true;
  $("tidalGuard").dataset.state = "active";
  $("syncLog").innerHTML = "";
  setLogExpanded(false);
  const analyzing = analyzeMode && route === "yt";
  $("syncTitle").textContent = analyzing ? "Analizando" : "Sincronizando";
  $("syncSub").textContent = analyzing
    ? "Buscando coincidencias en Tidal — no se modifica tu biblioteca"
    : ROUTES[route].syncSub;

  let options = {};
  if (route === "st") {
    options = reimportName
      ? { mode: "reimport", playlistName: reimportName }
      : state.stMode === "uri"
        ? { mode: "uri", uri: state.stUri.trim() }
        : state.stMode === "playlists"
          ? { mode: "playlists", playlistIds: [...state.selected] }
          : { mode: state.stMode };
  } else if (route === "yt") {
    // F2a: analyze = preview (no crea playlist, escribe CSV/TXT).
    // F2c: targetName opcional → --ytmusic-target-name en el CLI.
    const targetName = ($("ytTargetName").value || "").trim();
    options = {
      mode: ytMode,
      playlists: [...state.selected],
      ...(targetName ? { targetName } : {}),
    };
  } else {
    if (shareFavorites) {
      // F2b: export single-account — favoritos → playlist compartible.
      options = {
        mode: "favorites-export",
        playlistName: ($("shareFavoritesName").value || "").trim() || "Mis favoritos",
      };
    } else {
      // tt (D7): playlist de la cuenta origen + destino elegido.
      // Favoritos como destino exige el sentinel (el servicio lo interpreta);
      // playlist existente lleva su nombre exacto; "nueva" el nombre escrito.
      let targetName;
      if (state.ttTargetMode === "favorites") {
        targetName = TT_SOURCE_FAVORITES;
      } else if (state.ttTargetMode === "existing") {
        targetName = state.ttTargetName;
      } else {
        targetName = state.playlistName;
      }
      options = {
        source: state.ttSource || TT_SOURCE_FAVORITES,
        targetName,
      };
    }
  }

  const offLine = window.relay.onSyncLine((line) => {
    const clean = cleanLogLine(line);
    if (!clean) return;
    // Las líneas PROGRESS (progreso en vivo) y SUMMARY (contrato D2) actualizan
    // el estado pero no ensucian el log visual: el JSON del SUMMARY no es
    // legible para el usuario (los números ya se ven en el anillo y stats).
    if (/^(PROGRESS|SUMMARY) /.test(clean)) {
      if (SummaryParser.handleLine(state.realStats, clean)) updateRealStats();
      return;
    }
    if (state.route === "yt") updateTidalGuardStatus(clean);
    addLog(clean, /error|could not|no se pudo/i.test(clean) ? "err" : undefined);
    if (SummaryParser.handleLine(state.realStats, clean)) updateRealStats();
  });

  let ended = false;
  const handleSyncExit = (res) => {
    if (ended) return;
    ended = true;
    offLine();
    offExit();
    $("ring").classList.remove("is-live");
    $("ring").classList.toggle("is-warn", state.realStats.not_found > 0);
    state.lastExit = res;

    // Fallback: si el CLI mandó el SUMMARY dentro de sync:exit (main.js
    // lo envía a propósito) y el stream lo perdió, usamos ese payload.
    if (!state.realStats.total && res.summary) {
      SummaryParser.applySummary(state.realStats, res.summary);
    }

    const wasCancelled = state.cancelRequested;
    state.cancelRequested = false;
    const status = SummaryParser.resolveExitStatus(
      state.realStats, res, wasCancelled
    );
    state.lastStatus = status;
    // La sync pudo crear o actualizar playlists en la cuenta destino:
    // invalidar la caché de listas tt para que la próxima pantalla 2
    // relea las playlists reales (una playlist nueva creada en la
    // cuenta destino no aparecería en el select si no).
    if (state.route === "tt") invalidateTtLists();

    if (status === "ok") {
      if (state.realStats.total) updateRealStats();
      else {
        $("ringPct").textContent = "Listo";
        $("ringCount").textContent = "sincronización completa";
        $("ringBar").style.strokeDashoffset = "0";
      }
      if (state.realStats.skipped > 0) {
        addLog(`${state.realStats.skipped.toLocaleString("es-ES")} pistas ya estaban en la cuenta destino y se omitieron`, "ok");
      }
      const completedWithIssues = state.realStats.not_found > 0;
      addLog(completedWithIssues ? "Sincronización completada con incidencias" : "Sincronización completada", completedWithIssues ? "warn" : "ok");
      $("syncTitle").textContent = completedWithIssues ? "Completado con incidencias" : "Sincronizado";
      $("syncSub").textContent = "Todo listo para revisar";
      $("btnCancelSync").hidden = true;
      $("btnShowResults").hidden = false;
      state.syncDone = true;
      state.syncElapsed = 0;
    } else if (status === "cancelled") {
      // D6: cancelación real con resultados parciales — nunca "código null"
      if (state.realStats.total) updateRealStats();
      addLog("Sincronización cancelada", "warn");
      $("syncTitle").textContent = "Cancelado";
      $("syncSub").textContent = "Se conservan los resultados parciales";
      $("btnCancelSync").hidden = true;
      $("btnShowResults").hidden = false;
      state.syncDone = true;
    } else {
      if (state.realStats.total) updateRealStats();
      addLog(`La sincronización falló (${res.error || `código ${res.code}`})`, "err");
      setLogExpanded(true);
      $("syncTitle").textContent = "Error";
      $("syncSub").textContent = "Revisa el registro para más detalles";
      $("btnCancelSync").hidden = true;
      $("btnShowResults").hidden = false;
      state.syncDone = true;
    }
  };

  const offExit = window.relay.onSyncExit(handleSyncExit);
  currentExitHandler = handleSyncExit;

  let res = null;
  try {
    res = await window.relay.syncStart({ route, options });
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }

  // Defensa: si main.js rechaza ANTES de iniciar (modo desconocido,
  // argumentos faltantes, proceso ocupado) no llega sync:exit y la UI
  // quedaría bloqueada en el paso 3. Sintetizar el fallo aquí.
  if (!ended && res && !res.ok) {
    handleSyncExit({
      ok: false,
      code: -1,
      error: res.error || "No se pudo iniciar la sincronización",
    });
  }
}

/* Sync demo */
function startSyncDemo() {
  const route = state.route;
  const total = routeTotal();
  const speed = route === "tt" ? 150 : 55;

  $("btnCancelSync").hidden = false;
  $("btnCancelSync").disabled = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "0%";
  $("ringCount").textContent = `0 / ${total} pistas`;
  $("ringBar").style.strokeDashoffset = String(RING_C);
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statRate").textContent = "0/s";
  $("syncLog").innerHTML = "";
  setLogExpanded(false);
  $("syncTitle").textContent = "Preparando...";
  $("syncSub").textContent = ROUTES[route].syncSub;

  addLog("Iniciando sincronización local");
  if (route === "tt") {
    addLog(`Copiando ${total} favoritos desde la cuenta origen`);
  }

  let processed = 0;
  let matched = 0;
  let missing = 0;
  let elapsed = 0;

  state.syncTimer = setInterval(() => {
    elapsed += 0.25;
    const chunk = Math.min(Math.floor(speed * 0.25), total - processed);
    if (chunk > 0) {
      processed += chunk;
      if (route === "tt") matched += chunk;
      else {
        const m = Math.floor(chunk * 0.965);
        matched += m;
        missing += chunk - m;
      }
    }

    $("ringPct").textContent = Math.round((processed / total) * 100) + "%";
    $("ringCount").textContent = `${processed} / ${total} pistas`;
    $("ringBar").style.strokeDashoffset = String(RING_C * (1 - processed / total));
    $("statMatched").textContent = String(matched);
    $("statMissing").textContent = String(missing);
    $("statRate").textContent = speed + "/s";

    const milestones = route === "tt"
      ? [{ name: state.playlistName, count: total }]
      : selectedPlaylists().reduce((acc, p) => {
          acc.cum += p.count;
          if (acc.cum <= processed && !acc.used.has(p.id)) {
            acc.used.add(p.id);
            acc.list.push(p);
          }
          return acc;
        }, { cum: 0, used: new Set(), list: [] }).list;

    milestones.forEach((p) => {
      if (route === "tt") {
        if (processed >= total) {
          addLog(`Copiados ${total} favoritos a "${p.name}"`, "ok");
          addLog("Playlist creada en Tidal", "ok");
        }
        return;
      }
      addLog(`Analizadas "${p.name}": ${p.count} pistas`);
      const m = Math.floor(p.count * 0.965);
      addLog(`Coincidencias: ${m}/${p.count} encontradas (${((m / p.count) * 100).toFixed(1)}%)`, "ok");
      if (!p.liked) addLog(`Playlist de Tidal creada: "${p.name}"`, "ok");
    });

    if (processed >= total) {
      clearInterval(state.syncTimer);
      state.syncElapsed = elapsed;
      const completedWithIssues = missing > 0;
      addLog(completedWithIssues ? "Sincronización completada con incidencias" : "Sincronización completada", completedWithIssues ? "warn" : "ok");
      $("syncTitle").textContent = completedWithIssues ? "Completado con incidencias" : "Sincronizado";
      $("syncSub").textContent = "Todo listo para revisar";
      $("btnCancelSync").hidden = true;
      $("btnShowResults").hidden = false;
      state.syncDone = true;
    }
  }, 250);
}

function startSync() {
  if (REAL) startSyncReal(state.route);
  else startSyncDemo();
}

/* ---------- Navegación: dock ---------- */
routeTiles.forEach((tile) => {
  tile.addEventListener("click", () => selectRoute(tile.dataset.route));
});

/* Stepper navegable hacia atrás (nunca durante la sincronización:
   ahí el único camino es Cancelar o Ver resultados). */
stepNavs.forEach((li) => {
  const btn = li.querySelector(".stepper__btn");
  if (!btn) return;
  btn.addEventListener("click", () => {
    const n = Number(li.dataset.stepnav);
    if (n < state.step && state.step !== 3) goTo(n);
  });
});

/* F2b: export single-account — convierte los favoritos de Tidal en una
   playlist compartible (--tidal-favorites-to-playlist, .session.yml). */
$("btnShareFavorites").addEventListener("click", () => {
  if (state.syncStarting) return;
  const name = ($("shareFavoritesName").value || "").trim();
  if (!name) {
    $("shareFavoritesName").focus();
    return;
  }
  state.shareFavorites = true;
  state.syncDone = false;
  state.played = false;
  goTo(3);
  startSync();
});

/* F2a: preview — analiza las playlists seleccionadas sin crear nada en
   Tidal (corre --ytmusic-analyze por playlist; escribe CSV/TXT). */
$("btnAnalyze").addEventListener("click", () => {
  if (state.syncStarting || !reviewScopeReady()) return;
  state.ytMode = "analyze";
  state.syncStarting = true;
  goTo(3);
  startSync();
  state.syncStarting = false;
});

$("btnNext").addEventListener("click", () => {
  if (state.step === 1 && needConnected()) goTo(2);
  else if (state.step === 2) openReview();
  else if (state.step === 4) {
    state.syncDone = false;
    state.played = false;
    state.cancelRequested = false;
    // El usuario pudo crear playlists nuevas en la cuenta destino
    // después de la sync: releer las listas tt al volver a elegir.
    if (REAL && state.route === "tt") invalidateTtLists();
    goTo(2);
  }
});

$("btnBack").addEventListener("click", () => {
  // En el paso 3 no hay "Volver" (oculto): Cancelar conserva los
  // resultados parciales y es el único camino de salida de la sync.
  if (state.step === 2) goTo(1);
});

$("btnCancelSync").addEventListener("click", () => {
  if (REAL) {
    if (state.cancelRequested) return; // ya se está cancelando
    state.cancelRequested = true; // marca la cancelación ANTES de matar (D6)
    window.relay.syncCancel().catch(() => {});
    addLog("Cancelando...", "warn");
    // Fallback: si sync:exit nunca llega (kill falló, proceso colgado),
    // no dejar la UI en "Cancelando..." para siempre.
    cancelFallbackTimer = setTimeout(() => {
      if (!state.syncDone && currentExitHandler) {
        currentExitHandler({
          ok: false,
          code: -1,
          error: "La sincronización no respondió a la cancelación",
        });
      }
    }, 15000);
    return;
  }
  clearInterval(state.syncTimer);
  addLog("Sincronización cancelada por el usuario", "warn");
  $("btnCancelSync").disabled = true;
  state.syncDone = false;
  state.cancelRequested = true;
  setTimeout(() => goTo(2), REDUCED ? 50 : 800);
});

$("btnShowResults").addEventListener("click", () => goTo(4));
$("btnReviewCancel").addEventListener("click", closeReview);
$("btnReviewBack").addEventListener("click", closeReview);
$("btnReviewConfirm").addEventListener("click", confirmReview);
$("reviewBackdrop").addEventListener("click", closeReview);
$("reviewPanel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeReview();
    return;
  }
  // Trampa de foco mínima: Tab cicla dentro del diálogo (a11y).
  if (event.key === "Tab") {
    const focusables = $("reviewPanel").querySelectorAll(
      "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])"
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
});

/* ---------- Conexión YouTube Music ----------
   Flujo principal: OAuth de escritorio en el navegador del sistema. La
   cookie manual queda disponible como compatibilidad avanzada. */
let ytSetupBusy = false;
let ytOAuthBusy = false;

function openYtSetupModal() {
  const panel = $("ytSetupPanel");
  $("ytCookieInput").value = "";
  $("btnYtSetupSave").disabled = true;
  $("ytAdvanced").open = false;
  setYtOAuthBusy(false);
  setYtSetupStatus("");
  $("ytSetupBackdrop").hidden = false;
  panel.hidden = false;
  panel.setAttribute("tabindex", "-1");
  panel.focus();
}

function closeYtSetupModal() {
  if (ytOAuthBusy && REAL) window.relay.ytmusicOAuthCancel().catch(() => {});
  ytOAuthBusy = false;
  $("ytSetupPanel").hidden = true;
  $("ytSetupBackdrop").hidden = true;
  $("btnConnectYouTube").focus();
}

function setYtSetupStatus(msg, kind) {
  const st = $("ytSetupStatus");
  const wrap = $("ytSetupStatusWrap");
  st.textContent = msg;
  wrap.hidden = !msg;
  if (msg) wrap.dataset.kind = kind || "neutral";
  else delete wrap.dataset.kind;
}

function setYtOAuthBusy(busy) {
  ytOAuthBusy = busy;
  const button = $("btnYtOAuthStart");
  button.disabled = busy;
  button.textContent = busy ? "Esperando confirmación…" : "Continuar con Google";
  $("btnYtOAuthCancel").hidden = !busy;
  $("ytOAuthCard").dataset.busy = String(busy);
}

async function startYtOAuth() {
  if (ytOAuthBusy) return;
  setYtOAuthBusy(true);
  setYtSetupStatus("Se abrió tu navegador. Elegí una cuenta y autorizá el acceso de solo lectura.", "busy");

  let res;
  try {
    res = REAL
      ? await window.relay.ytmusicOAuthStart()
      : await new Promise((resolve) => setTimeout(() => resolve({ ok: true, label: "Cuenta de prueba" }), 450));
  } catch (err) {
    res = { ok: false, error: err && err.message ? err.message : String(err) };
  }

  if (res.ok) {
    setYtSetupStatus("Cuenta conectada. Preparando tu biblioteca…", "ok");
    if (REAL) {
      try { await refreshEnv(); } catch { /* El estado visible ya confirma la conexión. */ }
    }
    applyEnvToConnect();
    markConnected("ytmusic", res.label || "Conectado con Google");
    $("dockHint").textContent = "";
    setYtOAuthBusy(false);
    setTimeout(closeYtSetupModal, REDUCED ? 0 : 320);
    return;
  }

  setYtOAuthBusy(false);
  if (res.cancelled) {
    setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
    return;
  }
  if (res.code === "oauth_not_configured") $("ytAdvanced").open = true;
  setYtSetupStatus(res.error || "No se pudo completar la conexión con Google.", "error");
}

async function cancelYtOAuth() {
  if (!ytOAuthBusy) return;
  if (REAL) {
    try { await window.relay.ytmusicOAuthCancel(); } catch { /* El flujo también se cancela al cerrar. */ }
  }
  setYtOAuthBusy(false);
  setYtSetupStatus("Conexión cancelada. No se guardó ningún acceso.");
}

/* Extrae la cookie del texto pegado: si el texto trae líneas "cookie: valor"
   (bloque completo de Request Headers), toma el valor; si no, usa el texto
   tal cual (el usuario pegó solo la cookie). */
function extractCookieValue(raw) {
  const lines = String(raw || "").split(/\r?\n/);
  const line = lines.map((l) => l.trim()).find((l) => /^cookie:/i.test(l));
  if (line) return line.replace(/^cookie:\s*/i, "").trim();
  return String(raw || "").trim();
}

async function saveYtSetup() {
  if (ytSetupBusy) return;
  const cookieValue = extractCookieValue($("ytCookieInput").value);
  if (!cookieValue) return;
  // Validación temprana sin Python: ytmusicapi exige __Secure-3PAPISID para
  // recalcular el SAPISIDHASH (sapisid_from_cookie); sin él la sesión falla
  // en el backend con un mensaje confuso.
  if (!cookieValue.includes("__Secure-3PAPISID")) {
    setYtSetupStatus("Esa cookie no parece de una sesión autenticada de YouTube (falta __Secure-3PAPISID). Revisá que estés logueado en YouTube Music y copiá el valor de una petición a music.youtube.com/youtubei.", "error");
    return;
  }
  // X-Goog-AuthUser va fijo en 0 (cuenta única; ytmusicapi solo exige que el
  // header exista). El authorization se genera con el marcador SAPISIDHASH:
  // ytmusicapi lo recalcula real en cada request (el valor no importa).
  const block = `Cookie: ${cookieValue}\nX-Goog-AuthUser: 0\nauthorization: SAPISIDHASH 0_dummy`;
  ytSetupBusy = true;
  const btn = $("btnYtSetupSave");
  btn.disabled = true;
  setYtSetupStatus("Guardando y verificando la conexión manual…", "busy");
  let res;
  try {
    res = await window.relay.ytmusicSetup(block);
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }
  if (res.ok) {
    try {
      await refreshEnv();
    } catch {
      // El chequeo de entorno falló: dejar la UI en el estado actual.
    }
    applyEnvToConnect();
    if (envState && envState.ytmusicOk) markConnected("ytmusic", "Conexión manual");
    closeYtSetupModal();
    $("dockHint").textContent = "";
  } else {
    const detail = res.detail ? ` ${res.detail}` : "";
    setYtSetupStatus(
      res.error ? `${res.error}${detail}` : "No se pudo verificar la conexión manual.",
      "error"
    );
    btn.disabled = false;
  }
  ytSetupBusy = false;
}

$("ytCookieInput").addEventListener("input", (e) => {
  $("btnYtSetupSave").disabled = !e.target.value.trim() || ytSetupBusy;
});

$("btnYtOAuthStart").addEventListener("click", startYtOAuth);
$("btnYtOAuthCancel").addEventListener("click", cancelYtOAuth);
$("btnYtSetupSave").addEventListener("click", saveYtSetup);
$("btnYtSetupClose").addEventListener("click", closeYtSetupModal);
$("ytSetupBackdrop").addEventListener("click", closeYtSetupModal);

/* "Abrir YouTube Music": abre el navegador del sistema en music.youtube.com
   (el handler shell:openExternal de main.js solo permite esa URL). */
$("btnYtSetupOpen").addEventListener("click", () => {
  if (REAL) {
    window.relay.openExternal("https://music.youtube.com");
  } else {
    window.open("https://music.youtube.com", "_blank");
  }
});
$("ytSetupPanel").addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeYtSetupModal();
    return;
  }
  // Trampa de foco mínima: Tab cicla dentro del diálogo (a11y).
  if (event.key === "Tab") {
    const focusables = $("ytSetupPanel").querySelectorAll(
      "button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])"
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
});

/* ---------- Pantalla 4: resultados ---------- */
function renderResults() {
  if (REAL) renderResultsReal();
  else renderResultsDemo();
}

function setMissingCount(total, shown) {
  $("missingCount").textContent = total > shown
    ? `Mostrando ${shown} de ${total}`
    : `${total} ${total === 1 ? "canción" : "canciones"}`;
}

function renderResultsDemo() {
  const route = state.route;
  const total = routeTotal();
  const speed = route === "tt" ? 150 : 55;
  const isTt = route === "tt";
  const matched = isTt ? total : Math.floor(total * 0.965);
  const missing = total - matched;
  const cancelled = state.cancelRequested && !state.syncDone;
  setResultState(cancelled ? "cancelled" : (missing > 0 ? "completed-with-issues" : "completed"), cancelled
    ? "La sincronización se canceló antes de terminar."
    : missing > 0 ? `${matched} encontradas y ${missing} no encontradas.` : "Todas las pistas seleccionadas se copiaron.");

  $("resultHeroLabel").textContent = isTt ? "favoritos en Tidal" : "pistas en Tidal";
  $("resultBig").textContent = `${matched} / ${total}`;

  $("resultLabelPlaylists").textContent = isTt ? "Favoritos" : "Playlists creadas";
  $("resultPlaylists").textContent = isTt ? String(total) : String(selectedPlaylists().length);
  $("resultLabelMissing").textContent = isTt ? "Copiadas" : "No encontradas";
  $("resultMissing").textContent = isTt ? String(total) : String(missing);
  $("resultMissing").classList.toggle("stat__value--warn", !isTt && missing > 0);
  $("resultTime").textContent = fmtTime(state.syncElapsed || total / speed);
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = speed + "/s";
  $("resultLabelRate").textContent = isTt ? "Copiadas por segundo" : "Velocidad media";

  if (isTt) {
    $("ttBlock").hidden = false;
    $("missingBlock").hidden = true;
    $("ttPlaylistName").textContent = ttTargetLabel();
    return;
  }

  $("ttBlock").hidden = true;
  $("missingBlock").hidden = missing === 0;
  const list = $("missingList");
  list.innerHTML = "";
  const shown = Math.min(missing, MISSING_SONGS.length);
  setMissingCount(missing, shown);
  MISSING_SONGS.slice(0, shown).forEach((m) => {
    const li = document.createElement("li");
    li.className = "missing__item";
    const song = document.createElement("span");
    song.className = "missing__song";
    song.textContent = m.song;
    const artist = document.createElement("span");
    artist.className = "missing__artist";
    artist.textContent = ` · ${m.artist}`;
    song.appendChild(artist);
    li.appendChild(song);
    list.appendChild(li);
  });
}

async function renderResultsReal() {
  const route = state.route;
  // F2b: el export single-account (favoritos → playlist) renderiza como un
  // flujo normal (encontradas/no encontradas), no como copia tt.
  const isTt = route === "tt" && state.lastJobKind !== "favorites-export";
  const s = state.realStats;
  const missing = s.not_found;
  const elapsed = state.lastExit && typeof state.lastExit.elapsed === "number"
    ? state.lastExit.elapsed
    : 0;
  const status = state.lastStatus === "cancelled"
    ? "cancelled"
    : (s.status === "error" || (state.lastExit && !state.lastExit.ok)
        ? "failed"
        : (missing > 0 ? "completed-with-issues" : "completed"));
  // total del SUMMARY = pistas NUEVAS; el hero muestra el total real de la
  // playlist origen (nuevas + ya existentes omitidas por dedup).
  const sourceTotal = s.total + s.skipped;
  setResultState(status, status === "cancelled"
    ? "La sincronización se canceló; se muestran los resultados parciales."
    : status === "failed"
      ? "La sincronización no terminó. Revisa el registro y vuelve a intentarlo."
      : isTt
        ? (s.skipped > 0
            ? `${s.matched} copiadas, ${s.skipped} ya existentes${missing > 0 ? `, ${missing} no se pudieron copiar` : ""}.`
            : missing > 0 ? `${s.matched} copiadas y ${missing} no se pudieron copiar.` : "Todas las pistas se copiaron.")
        : missing > 0 ? `${s.matched} encontradas y ${missing} no encontradas.` : "Todas las pistas procesadas se copiaron.");

  $("resultHeroLabel").textContent = isTt ? "canciones en la cuenta destino" : "pistas en Tidal";
  // Ruta tt: el hero más compacto deja ver la lista de no copiadas sin scroll.
  $("resultHero").classList.toggle("result-hero--compact", isTt);
  $("resultBig").textContent = s.total ? `${s.matched} / ${sourceTotal}` : "Sin datos";

  $("resultLabelPlaylists").textContent = isTt ? "Copiadas" : "Playlists sincronizadas";
  $("resultPlaylists").textContent = isTt ? (s.total ? String(s.matched) : "Sin datos") : String(s.playlists);
  $("resultLabelMissing").textContent = isTt ? "Ya existentes" : "No encontradas";
  $("resultMissing").textContent = isTt
    ? (s.total ? String(s.skipped) : "Sin datos")
    : (s.total ? String(missing) : "Sin datos");
  $("resultMissing").classList.toggle("stat__value--warn", !isTt && missing > 0);
  $("resultTime").textContent = elapsed ? fmtTime(elapsed) : "No disponible";
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "No disponible";
  $("resultLabelRate").textContent = isTt ? "Copiadas por segundo" : "Velocidad media";

  if (isTt) {
    $("ttBlock").hidden = false;
    // Las pistas que no se pudieron copiar van ANTES de "Tu playlist":
    // es la información que el usuario busca al abrir resultados.
    const ttEl = $("ttBlock");
    const missingEl = $("missingBlock");
    if (ttEl.nextElementSibling === missingEl) {
      missingEl.parentNode.insertBefore(missingEl, ttEl);
    }
    $("ttPlaylistName").textContent = ttTargetLabel();
    $("ttSkippedLine").textContent = s.skipped > 0
      ? `${s.skipped.toLocaleString("es-ES")} canciones ya estaban en la cuenta destino y se omitieron`
      : "Se actualiza en cada sincronización.";
    renderTtFailedList(s);
    return;
  }

  $("ttBlock").hidden = true;
  $("missingBlock").hidden = false;

  let res;
  try {
    res = await window.relay.readNotFound();
  } catch {
    res = { lines: [] };
  }
  const list = $("missingList");
  list.innerHTML = "";

  // El bridge actual abre el archivo más reciente; no distingue formatos.
  $("missingTitle").textContent = "No encontradas en Tidal";
  $("btnExportCsv").textContent = "Abrir lista";
  $("btnExportCsv").hidden = false;
  $("btnExportTxt").hidden = true;

  // F1a: el reimport solo aplica a la ruta st (los IDs de "songs not
  // found" de Spotify son los que el script sabe reintentar: el archivo
  // de yt/tt lleva IDs de YT Music/Tidal que el script no procesa), y
  // solo tiene sentido cuando quedaron canciones sin encontrar.
  const reimportBlock = $("reimportBlock");
  if (reimportBlock) {
    reimportBlock.hidden = !(route === "st" && missing > 0);
  }

  // Los archivos arrancan con cabeceras ("=====", "Playlist: X"): no
  // son pistas y no deben renderizarse como ítems.
  const trackLines = res.lines.filter(
    (l) => !/^=+$/.test(l.trim()) && !/^Playlist: /i.test(l.trim())
  );
  const shown = Math.min(trackLines.length, 50);
  setMissingCount(trackLines.length, shown);
  $("missingBlock").hidden = trackLines.length === 0;
  trackLines.slice(0, 50).forEach((line) => {
    const li = document.createElement("li");
    li.className = "missing__item";
    const [song, ...rest] = line.split(" - ");
    const songEl = document.createElement("span");
    songEl.className = "missing__song";
    songEl.textContent = song;
    const artistEl = document.createElement("span");
    artistEl.className = "missing__artist";
    artistEl.textContent = rest.length ? ` · ${rest.join(" - ")}` : "";
    songEl.appendChild(artistEl);
    li.appendChild(songEl);
    list.appendChild(li);
  });
}

/* Lista de pistas que no se pudieron copiar (ruta tt). La fuente es el
   SUMMARY de ESTA corrida (state.realStats.failed), no un archivo de una
   corrida anterior; por eso los botones de exportación se ocultan. */
function renderTtFailedList(s) {
  const failed = s.failed || [];
  const count = s.failed_count || failed.length;
  const list = $("missingList");
  list.innerHTML = "";
  $("missingTitle").textContent =
    count > 0 ? `No se pudieron copiar (${count})` : "No se pudieron copiar";
  $("btnExportCsv").hidden = true;
  $("btnExportTxt").hidden = true;
  $("missingBlock").hidden = count === 0;
  if (count === 0) return;
  const shown = Math.min(failed.length, 50);
  setMissingCount(count, shown);
  failed.slice(0, shown).forEach((m) => {
    const li = document.createElement("li");
    li.className = "missing__item";
    const song = document.createElement("span");
    song.className = "missing__song";
    song.textContent = m.name || "Tema desconocido";
    const artist = document.createElement("span");
    artist.className = "missing__artist";
    artist.textContent = ` · ${m.artist || "Artista desconocido"}`;
    song.appendChild(artist);
    li.appendChild(song);
    list.appendChild(li);
  });
}

/* F1a: reintentar canciones no encontradas (ruta st). Arranca la sync
   en modo reimport con la playlist destino elegida y navega al paso 3. */
$("btnReimport").addEventListener("click", () => {
  if (state.syncStarting) return;
  const name = ($("reimportName").value || "").trim() || "Canciones recuperadas";
  state.reimportName = name;
  state.syncDone = false;
  state.played = false;
  goTo(3);
  startSync();
});

$("btnExportCsv").addEventListener("click", () => {
  if (REAL) {
    window.relay.exportOpen().catch(() => {});
    return;
  }
  const csv = MISSING_SONGS.map((m) => `"${m.song}","${m.artist}"`).join("\n");
  download("no-encontradas.csv", "song,artist\n" + csv + "\n");
});

$("btnExportTxt").addEventListener("click", () => {
  if (REAL) {
    window.relay.exportOpen().catch(() => {});
    return;
  }
  const txt = MISSING_SONGS.map((m) => `${m.song} - ${m.artist}`).join("\n");
  download("songs not found.txt", txt + "\n");
});

function download(name, content) {
  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

/* ---------- Init ---------- */
if (REAL) {
  // En Electron la app ES la ventana: sin marco fingido ni fondo de demo.
  initReal();
} else {
  $("pageNote").textContent = "Prototipo de UI. Interacción simulada con datos de ejemplo. No conecta cuentas reales.";
  selectRoute("st");
  updateDock();

  /* Vista previa por hash (solo demo): #N[-ruta] */
  (function initFromHash() {
    const parts = location.hash.replace("#", "").split("-");
    const n = parseInt(parts[0], 10);
    const route = parts[1] || "st";
    if (!Number.isInteger(n) || n < 1 || n > 4) return;
    selectRoute(ROUTES[route] ? route : "st");
    if (n >= 1) ROUTES[state.route].connect.forEach((s) => markConnected(s));
    if (n >= 2) {
      state.played = true;
      if (state.route === "tt") goTo(2);
      else {
        loadPlaylists();
        goTo(2);
      }
    }
    if (n >= 3) {
      playlistData().forEach((p) => state.selected.add(p.id));
      goTo(3);
      startSyncDemo();
    }
    if (n === 4) {
      playlistData().forEach((p) => state.selected.add(p.id));
      state.syncDone = true;
      goTo(4);
    }
  })();
}
