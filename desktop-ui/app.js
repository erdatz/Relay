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
  stUri: "",
  playlistName: "Mis favoritos",
  ttSource: TT_SOURCE_FAVORITES, // playlist de la cuenta origen (D7)
  syncTimer: null,
  syncDone: false,
  syncElapsed: 0,
  played: false, // si la demo de sync ya se ejecutó
  cancelRequested: false, // true cuando el usuario pidió cancelar (D6)
  lastExit: null, // último payload de sync:exit (resumen + elapsed, T-13)
  realStats: SummaryParser.createStats(), // stats parseadas del CLI real (D4)
};

/* ---------- Referencias ---------- */
const $ = (id) => document.getElementById(id);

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
  return `${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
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
  });

  if (step === 1) selectRoute(state.route);
  if (step === 2) renderSelect();
  if (step === 4) renderResults();
  updateDock();
}

function needConnected() {
  return ROUTES[state.route].connect.every((s) => state.connected[s]);
}

function updateDock() {
  const back = $("btnBack");
  const next = $("btnNext");
  const hint = $("dockHint");

  if (state.step === 1) {
    back.hidden = true;
    next.hidden = true;
    hint.textContent = needConnected() ? "Todo listo para continuar" : "Conecta las cuentas para continuar";
  } else if (state.step === 2) {
    back.hidden = false;
    next.hidden = false;
    next.textContent = "Continuar";
    if (state.route === "tt") {
      // Origen: sentinel de favoritos por defecto; si eligió "Otra
      // playlist…" debe escribir el nombre para poder continuar.
      const customActive = $("ttSourceSelect").value === "__custom__";
      next.disabled = customActive && !state.ttSource.trim();
      hint.textContent = customActive
        ? "Escribe el nombre de la playlist en la cuenta origen"
        : "La playlist se crea o actualiza en la cuenta destino en cada ejecución";
    } else if (state.route === "st" && REAL) {
      const uriMode = state.stMode === "uri";
      next.disabled = uriMode && !state.stUri.trim();
      hint.textContent = uriMode
        ? "Pega el enlace o el ID de una playlist"
        : state.stMode === "favorites"
          ? "Se sincronizarán tus favoritos"
          : "Se sincronizarán playlists y favoritos";
    } else {
      next.disabled = state.selected.size === 0;
      hint.textContent = state.selected.size
        ? `${state.selected.size} playlists seleccionadas`
        : "Elige al menos una playlist";
    }
  } else if (state.step === 3) {
    back.hidden = false;
    next.hidden = true;
    hint.textContent = "";
  } else {
    back.hidden = true;
    next.hidden = false;
    next.textContent = "Nueva sincronización";
    next.disabled = false;
    hint.textContent = "";
  }

  $("dock").classList.toggle("dock--solo", back.hidden && next.hidden);
}

/* ---------- Conexión (demo) ---------- */
const SERVICES = {
  spotify: { btn: "btnConnectSpotify", card: "cardSpotify", state: "stateSpotify", chip: "chipSpotify" },
  ytmusic: { btn: "btnConnectYouTube", card: "cardYouTube", state: "stateYouTube", chip: "chipYouTube" },
  tidal:   { btn: "btnConnectTidal",   card: "cardTidal",   state: "stateTidal",   chip: "chipTidal" },
  tidalSource: { btn: "btnConnectTidalSource", card: "cardTidalSource", state: "stateTidalSource", chip: "chipTidal" },
  tidalTarget: { btn: "btnConnectTidalTarget", card: "cardTidalTarget", state: "stateTidalTarget", chip: "chipTidal" },
};

function markConnected(name, label) {
  const s = SERVICES[name];
  state.connected[name] = true;
  $(s.btn).textContent = label || "Conectado";
  $(s.btn).disabled = true;
  $(s.btn).classList.add("is-connected");
  const st = $(s.state);
  st.dataset.state = "on";
  st.innerHTML = `<span class="state-dot"></span>${label || "Conectado"}`;
  $(s.card).classList.add("is-connected");
  $(s.chip).classList.add("is-on");
  accountStrip.hidden = false;
  updateDock();
}

function connectProvider(name) {
  const s = SERVICES[name];
  $(s.btn).disabled = true;
  $(s.btn).textContent = "Conectando...";
  const st = $(s.state);
  st.dataset.state = "busy";
  st.innerHTML = '<span class="state-dot"></span>Abriendo navegador...';
  accountStrip.hidden = false;

  setTimeout(() => markConnected(name), REDUCED ? 100 : 1300);
}

/* ---------- Conexión (real, Electron) ---------- */
let envState = null;

async function refreshEnv() {
  envState = await window.relay.envCheck();
  return envState;
}

function applyEnvToConnect() {
  if (!envState) return;
  // El botón sigue habilitado (permite re-ejecutar OAuth), pero el estado
  // muestra lo que ya hay configurado.
  if (envState.spotifyOk || envState.spotifyToken) markConnected("spotify", envState.spotifyToken ? "Sesión guardada" : "Configurado");
  if (envState.tidalSession) markConnected("tidal", "Sesión guardada");
  if (envState.tidalSource) markConnected("tidalSource", "Sesión guardada");
  if (envState.tidalTarget) markConnected("tidalTarget", "Sesión guardada");
  if (envState.ytmusicOk) markConnected("ytmusic", "Sesión guardada");

  const note = $("pageNote");
  const checks = [
    envState.pythonOk ? "CLI OK" : "CLI no encontrado",
    envState.spotifyOk ? "config Spotify OK" : "config Spotify pendiente",
    envState.tidalSession ? "sesión Tidal OK" : "sesión Tidal pendiente",
    envState.tidalSource ? "Tidal origen OK" : "Tidal origen pendiente",
    envState.tidalTarget ? "Tidal destino OK" : "Tidal destino pendiente",
    envState.ytmusicOk ? "YT Music OK" : "YT Music pendiente",
  ];
  note.textContent = `App real · ${checks.join(" · ")}`;
  note.style.color = "var(--text-faint)";
}

async function realAuth(name) {
  const s = SERVICES[name];
  $(s.btn).disabled = true;
  $(s.btn).textContent = "Conectando...";
  const st = $(s.state);
  st.dataset.state = "busy";
  st.innerHTML = '<span class="state-dot"></span>Abriendo navegador...';
  accountStrip.hidden = false;
  $("dockHint").textContent = "Completa la autorización en el navegador";

  const offLine = window.relay.onAuthLine((line) => {
    $("dockHint").textContent = cleanLogLine(line).slice(0, 80);
  });

  // Cuentas de la copia (tt): auth:start("tidal", {account}) para que
  // main.js abra .session_source.yml / .session_target.yml (D7).
  const account = name === "tidalSource" ? "source" : name === "tidalTarget" ? "target" : null;
  const res = await window.relay.authStart(account ? "tidal" : name, account ? { account } : undefined);
  offLine();
  await refreshEnv();
  applyEnvToConnect();

  if (res.ok && envState) {
    const ok = name === "spotify" ? envState.spotifyOk || envState.spotifyToken
      : name === "tidal" ? envState.tidalSession
      : name === "tidalSource" ? envState.tidalSource
      : name === "tidalTarget" ? envState.tidalTarget
      : envState.ytmusicOk;
    if (ok) {
      markConnected(name, "Conectado");
      $("dockHint").textContent = "";
      return;
    }
  }
  // Fallo: restaurar el botón y explicar
  $(s.btn).disabled = false;
  $(s.btn).textContent = name === "ytmusic" ? "Conectar con YouTube Music"
    : name === "tidalSource" ? "Conectar cuenta origen"
    : name === "tidalTarget" ? "Conectar cuenta destino"
    : `Conectar con ${name === "spotify" ? "Spotify" : "Tidal"}`;
  st.dataset.state = "off";
  st.innerHTML = '<span class="state-dot"></span>No conectado';
  $("dockHint").textContent = res.error
    ? `No se pudo conectar: ${res.error}`
    : "No se detectó la sesión. Revisa la configuración en config.yml";
}

/* ---------- Init del modo real ---------- */
function initReal() {
  $("winMin").addEventListener("click", () => window.relay.winMinimize());
  $("winMax").addEventListener("click", () => window.relay.winMaximize());
  $("winClose").addEventListener("click", () => window.relay.winClose());

  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => realAuth(name));
  });

  refreshEnv().then(applyEnvToConnect);
}

/* ---------- Conexión (demo) ---------- */
if (!REAL) {
  Object.keys(SERVICES).forEach((name) => {
    $(SERVICES[name].btn).addEventListener("click", () => connectProvider(name));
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
  $("selectTools").hidden = isTt || (REAL && state.route === "st");

  if (isTt) {
    $("ttSourceBlock").hidden = false;
    $("nameHint").textContent = REAL
      ? "Se crea o actualiza en la cuenta destino en cada ejecución."
      : `Se copiarán ${TIDAL_FAVORITES} favoritos. La playlist se crea o actualiza en cada ejecución.`;
    const sel = $("ttSourceSelect");
    const custom = $("ttSourceCustom");
    if (state.ttSource && state.ttSource !== TT_SOURCE_FAVORITES) {
      sel.value = "__custom__";
      custom.value = state.ttSource;
      custom.hidden = false;
    } else {
      sel.value = TT_SOURCE_FAVORITES;
      custom.value = "";
      custom.hidden = true;
    }
    updateDock();
    return;
  }

  if (REAL && state.route === "yt") {
    loadYtPlaylists();
    return;
  }

  if (!REAL && !state.played) loadPlaylists();
}

/* Lista real de YouTube Music */
async function loadYtPlaylists() {
  const skeleton = $("playlistSkeleton");
  const list = $("playlistList");
  const actions = $("selectActions");
  skeleton.hidden = false;
  list.hidden = true;
  actions.hidden = true;

  const res = await window.relay.listYtmusic();
  skeleton.hidden = true;
  if (!res.ok) {
    $("selectSub").textContent = `No se pudo listar YouTube Music (código ${res.error}). Revisa la conexión.`;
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

  setTimeout(() => {
    skeleton.hidden = true;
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

$("playlistName").addEventListener("input", (e) => {
  state.playlistName = e.target.value.trim() || "Mis favoritos";
});

/* Origen de la copia (tt): sentinel de favoritos por defecto (D7) u
   otra playlist nombrada de la cuenta origen. */
$("ttSourceSelect").addEventListener("change", (e) => {
  const custom = $("ttSourceCustom");
  custom.hidden = e.target.value !== "__custom__";
  if (e.target.value !== "__custom__") {
    state.ttSource = TT_SOURCE_FAVORITES;
    custom.value = "";
  } else {
    state.ttSource = custom.value.trim();
  }
  updateDock();
});

$("ttSourceCustom").addEventListener("input", (e) => {
  state.ttSource = e.target.value.trim();
  updateDock();
});

/* Modos de sync de Spotify (real) */
document.querySelectorAll('input[name="stMode"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    state.stMode = radio.value;
    $("stUriInput").hidden = radio.value !== "uri";
    $("stUriHint").hidden = radio.value !== "uri";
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
  log.scrollTop = log.scrollHeight;
}

/* Limpieza de líneas del CLI real */
function cleanLogLine(line) {
  return line.replace(/^\s*((INFO|WARNING|ERROR|DEBUG):[^:]+:)\s*/, "").trim();
}

/* El parseo vive en summary-parser.js (module puro, verificable con
   node): SUMMARY <json> primero, regex legacy como fallback (D4/REQ-101). */
function updateRealStats() {
  const s = state.realStats;
  if (!s.total) return;
  const pct = SummaryParser.progressPct(s);
  $("ringPct").textContent = pct + "%";
  $("ringCount").textContent = `${s.matched} / ${s.total} pistas`;
  $("ringBar").style.strokeDashoffset = String(RING_C * (1 - s.matched / s.total));
  $("statMatched").textContent = String(s.matched);
  $("statMissing").textContent = String(s.not_found);
  $("statRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "—";
}

/* Sync real (Electron) */
async function startSyncReal(route) {
  state.realStats = SummaryParser.createStats();
  state.cancelRequested = false;

  $("btnCancelSync").hidden = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "En vivo";
  $("ringCount").textContent = "ejecutando el CLI";
  $("ringBar").style.strokeDashoffset = String(RING_C * 0.63);
  $("ring").classList.add("is-live");
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statRate").textContent = "—";
  $("syncLog").innerHTML = "";
  $("syncTitle").textContent = "Sincronizando";
  $("syncSub").textContent = ROUTES[route].syncSub;

  let options = {};
  if (route === "st") {
    options = state.stMode === "uri"
      ? { mode: "uri", uri: state.stUri.trim() }
      : { mode: state.stMode };
  } else if (route === "yt") {
    options = { playlists: [...state.selected] };
  } else {
    // tt (D7): playlist de la cuenta origen + nombre en la cuenta destino
    options = {
      source: state.ttSource || TT_SOURCE_FAVORITES,
      targetName: state.playlistName,
    };
  }

  const offLine = window.relay.onSyncLine((line) => {
    const clean = cleanLogLine(line);
    if (!clean) return;
    addLog(clean, /error|could not|no se pudo/i.test(clean) ? "err" : undefined);
    if (SummaryParser.handleLine(state.realStats, clean)) updateRealStats();
  });
  const offExit = window.relay.onSyncExit((res) => {
    offLine();
    offExit();
    $("ring").classList.remove("is-live");
    state.lastExit = res;

    const status = SummaryParser.resolveExitStatus(
      state.realStats, res, state.cancelRequested
    );

    if (status === "ok") {
      if (state.realStats.total) updateRealStats();
      else {
        $("ringPct").textContent = "Listo";
        $("ringCount").textContent = "sincronización completa";
        $("ringBar").style.strokeDashoffset = "0";
      }
      addLog("Sincronización completada", "ok");
      $("syncTitle").textContent = "Sincronizado";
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
      $("syncTitle").textContent = "Error";
      $("syncSub").textContent = "Revisa el registro para más detalles";
      $("btnCancelSync").disabled = false;
    }
  });

  await window.relay.syncStart({ route, options });
}

/* Sync demo */
function startSyncDemo() {
  const route = state.route;
  const total = routeTotal();
  const speed = route === "tt" ? 150 : 55;

  $("btnCancelSync").hidden = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "0%";
  $("ringCount").textContent = `0 / ${total} pistas`;
  $("ringBar").style.strokeDashoffset = String(RING_C);
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statRate").textContent = "0/s";
  $("syncLog").innerHTML = "";
  $("syncTitle").textContent = "Preparando...";
  $("syncSub").textContent = ROUTES[route].syncSub;

  addLog("Iniciando sincronización local");
  if (route === "tt") {
    addLog(`Copiando ${total} favoritos desde la cuenta origen`);
  } else {
    addLog("Nada se sube a servidores externos", "ok");
  }

  let processed = 0;
  let matched = 0;
  let missing = 0;
  let elapsed = 0;
  const rateLimitAt = route === "tt" ? -1 : Math.floor(total * 0.42);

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

    if (processed === rateLimitAt) {
      addLog("HTTP 429 de Tidal: límite de peticiones. Esperando 12s...", "warn");
    }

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
      addLog(`Analyzed "${p.name}": ${p.count} pistas`);
      const m = Math.floor(p.count * 0.965);
      addLog(`Match: ${m}/${p.count} encontradas (${((m / p.count) * 100).toFixed(1)}%)`, "ok");
      if (!p.liked) addLog(`Creada playlist de Tidal "${p.name}"`, "ok");
    });

    if (processed >= total) {
      clearInterval(state.syncTimer);
      state.syncElapsed = elapsed;
      addLog("Sincronización completada", "ok");
      $("syncTitle").textContent = "Sincronizado";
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

$("btnNext").addEventListener("click", () => {
  if (state.step === 1 && needConnected()) goTo(2);
  else if (state.step === 2 && (state.route === "tt" || (REAL && state.route === "st" && !(state.stMode === "uri" && !state.stUri.trim())) || state.selected.size > 0)) {
    goTo(3);
    startSync();
  } else if (state.step === 4) {
    state.syncDone = false;
    state.played = false;
    goTo(2);
  }
});

$("btnBack").addEventListener("click", () => {
  if (state.step === 2) goTo(1);
  else if (state.step === 3) {
    if (REAL) window.relay.syncCancel();
    else clearInterval(state.syncTimer);
    goTo(2);
  }
});

$("btnCancelSync").addEventListener("click", () => {
  if (REAL) {
    state.cancelRequested = true; // marca la cancelación ANTES de matar (D6)
    window.relay.syncCancel();
    addLog("Cancelando...", "warn");
    return;
  }
  clearInterval(state.syncTimer);
  addLog("Sincronización cancelada por el usuario", "err");
  $("btnCancelSync").disabled = true;
  setTimeout(() => goTo(2), REDUCED ? 50 : 800);
});

$("btnShowResults").addEventListener("click", () => goTo(4));

/* ---------- Pantalla 4: resultados ---------- */
function renderResults() {
  if (REAL) renderResultsReal();
  else renderResultsDemo();
}

function renderResultsDemo() {
  const route = state.route;
  const total = routeTotal();
  const speed = route === "tt" ? 150 : 55;
  const isTt = route === "tt";
  const matched = isTt ? total : Math.floor(total * 0.965);
  const missing = total - matched;

  $("resultHeroLabel").textContent = isTt ? "favoritos en Tidal" : "pistas en Tidal";
  $("resultBig").textContent = `${matched} / ${total}`;

  $("resultLabelPlaylists").textContent = isTt ? "Favoritos" : "Playlists creadas";
  $("resultPlaylists").textContent = isTt ? String(total) : String(selectedPlaylists().length);
  $("resultLabelMissing").textContent = isTt ? "Copiadas" : "No encontradas";
  $("resultMissing").textContent = isTt ? String(total) : String(missing);
  $("resultMissing").classList.toggle("stat__value--warn", !isTt);
  $("resultTime").textContent = fmtTime(state.syncElapsed || total / speed);
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = speed + "/s";
  $("resultLabelRate").textContent = isTt ? "Estado" : "Velocidad media";

  if (isTt) {
    $("ttBlock").hidden = false;
    $("missingBlock").hidden = true;
    $("ttPlaylistName").textContent = state.playlistName;
    return;
  }

  $("ttBlock").hidden = true;
  $("missingBlock").hidden = false;
  const list = $("missingList");
  list.innerHTML = "";
  MISSING_SONGS.slice(0, Math.min(missing, MISSING_SONGS.length)).forEach((m) => {
    const li = document.createElement("li");
    li.className = "missing__item";
    li.innerHTML = `
      <span class="missing__song">${m.song}<span class="missing__artist"> · ${m.artist}</span></span>
    `;
    list.appendChild(li);
  });
}

async function renderResultsReal() {
  const route = state.route;
  const isTt = route === "tt";
  const s = state.realStats;
  const missing = s.not_found;
  const elapsed = state.lastExit && typeof state.lastExit.elapsed === "number"
    ? state.lastExit.elapsed
    : 0;

  $("resultHeroLabel").textContent = isTt ? "favoritos en Tidal" : "pistas en Tidal";
  $("resultBig").textContent = s.total ? `${s.matched} / ${s.total}` : "—";

  $("resultLabelPlaylists").textContent = isTt ? "Favoritos" : "Playlists sincronizadas";
  $("resultPlaylists").textContent = isTt ? (s.total ? String(s.total) : "—") : String(s.playlists);
  $("resultLabelMissing").textContent = isTt ? "Copiadas" : "No encontradas";
  $("resultMissing").textContent = s.total ? String(missing) : "—";
  $("resultMissing").classList.toggle("stat__value--warn", !isTt && missing > 0);
  $("resultTime").textContent = elapsed ? fmtTime(elapsed) : "—";
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "—";
  $("resultLabelRate").textContent = isTt ? "Estado" : "Velocidad media";

  if (isTt) {
    $("ttBlock").hidden = false;
    $("missingBlock").hidden = true;
    $("ttPlaylistName").textContent = state.playlistName;
    return;
  }

  $("ttBlock").hidden = true;
  $("missingBlock").hidden = false;

  const res = await window.relay.readNotFound();
  const list = $("missingList");
  list.innerHTML = "";

  // En modo real los dos botones abren el archivo generado por el CLI
  $("btnExportCsv").textContent = "Abrir archivo";
  $("btnExportTxt").hidden = true;

  if (res.lines.length === 0) {
    const li = document.createElement("li");
    li.className = "missing__item";
    li.innerHTML = '<span class="missing__song">Sin no encontradas</span>';
    list.appendChild(li);
    $("missingBlock").querySelector(".missing__exports").style.opacity = "0.45";
  } else {
    $("missingBlock").querySelector(".missing__exports").style.opacity = "1";
    res.lines.slice(0, 50).forEach((line) => {
      const li = document.createElement("li");
      li.className = "missing__item";
      const [song, ...rest] = line.split(" - ");
      li.innerHTML = `<span class="missing__song">${song}<span class="missing__artist">${rest.length ? " · " + rest.join(" - ") : ""}</span></span>`;
      list.appendChild(li);
    });
  }
}

$("btnExportCsv").addEventListener("click", () => {
  if (REAL) {
    window.relay.exportOpen();
    return;
  }
  const csv = MISSING_SONGS.map((m) => `"${m.song}","${m.artist}"`).join("\n");
  download("no-encontradas.csv", "song,artist\n" + csv + "\n");
});

$("btnExportTxt").addEventListener("click", () => {
  if (REAL) {
    window.relay.exportOpen();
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
  initReal();
} else {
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
