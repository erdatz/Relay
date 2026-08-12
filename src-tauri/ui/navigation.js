/* ============================================================
   Relay - navigation.js
   Rutas, navegación entre pasos y el dock (botones siguiente/
   atrás + hints). La máquina de estados paso×ruta×modo vive acá
   (updateDock); los renderers de cada pantalla viven en sus
   propios módulos (render-*).

   Dependencias por globals: $, state, REAL, TT_SOURCE_FAVORITES,
   Selection, SyncRequest, DemoData, screens/stepNavs/routeTiles
   (dom.js), render-select (renderSelect), render-results
   (renderResults), modals (openReview/closeReview), render-sync
   (startSync).
   ============================================================ */

"use strict";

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

function renderSelectionSummary() {
  const summary = Selection.selectionScope({
    route: state.route,
    real: REAL,
    stMode: state.stMode,
    selected: state.selected,
    ttSource: state.ttSource,
    ttSourcePlaylists: state.ttSourcePlaylists,
    favoritesSentinel: TT_SOURCE_FAVORITES,
    demoData: DemoData,
    demoFavorites: DemoData.TIDAL_FAVORITES,
  });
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

function reviewScopeReady() {
  if (state.route === "tt") {
    if ($("ttSourceSelect").value === "__custom__" && !state.ttSource.trim()) return false;
    // Destino: favoritos y playlist existente no piden nombre; solo
    // "Crear playlist nueva…" (y la demo) lo exigen.
    if (REAL && state.ttTargetMode !== "new") return true;
    return Boolean(state.playlistName.trim());
  }
  if (REAL && state.route === "st") {
    if (state.stMode === "uri") return SyncRequest.isValidSpotifyUri(state.stUri.trim());
    if (state.stMode === "playlists") return state.selected.size > 0;
    if (state.stMode === "all" || state.stMode === "favorites") return true;
    return false;
  }
  return state.selected.size > 0;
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
      const uriOk = SyncRequest.isValidSpotifyUri(state.stUri.trim());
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

/* ---------- Listeners de navegación ---------- */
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

$("btnShowResults").addEventListener("click", () => goTo(4));
