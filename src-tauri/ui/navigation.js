/* ============================================================
   Relay - navigation.js
   Rutas, navegación entre pasos y el dock (botones siguiente/
   atrás + hints). La máquina de estados paso×ruta×modo vive acá
   (updateDock); los renderers de cada pantalla viven en sus
   propios módulos (render-*).

   Las rutas se modelan como pares origen→destino entre
   {spotify, ytmusic, tidal}; el id corto de cada par es el
   contrato que entiende el shell (st/yt/tt/ss/ts/ys/ty/sy).

   Dependencias por globals: $, state, REAL, TT_SOURCE_FAVORITES,
   Selection, SyncRequest, DemoData, screens/stepNavs/pickerOptions
   (dom.js), render-select (renderSelect), render-results
   (renderResults), modals (openReview/closeReview), render-sync
   (startSync).
   ============================================================ */

"use strict";

/* Rutas y taxonomía viven en route-model.js (módulo puro con tests);
   acá solo se consumen. */
const ROUTES = RouteModel.ROUTES;

/* ---------- Ruta ---------- */
function selectRoute(route) {
  if (!ROUTES[route]) return;
  if (state.route !== route) {
    // Cada par tiene su propia selección: al cambiar de ruta se resetea
    // el origen al sentinel del servicio (evita que una selección de
    // Tidal viaje a un par de Spotify).
    state.ttSource = RouteModel.sourceSentinel(route);
    state.ttTargetMode = "favorites";
    state.ttTargetName = "";
    state.selected = new Set();
  }
  state.route = route;

  const meta = ROUTES[route];
  pickerOptions.forEach((btn) => {
    const side = btn.dataset.pickerOption;
    const on = (side === "source" ? meta.source : meta.target) === btn.dataset.service;
    btn.classList.toggle("is-selected", on);
    btn.setAttribute("aria-checked", String(on));
    // Par inválido (YouTube → YouTube): solo el botón de DESTINO de
    // YouTube se deshabilita cuando el origen ya es YouTube. Los
    // orígenes nunca se deshabilitan (siempre hay un destino válido).
    const invalid =
      side === "target" &&
      btn.dataset.service === "ytmusic" &&
      meta.source === "ytmusic";
    btn.disabled = invalid;
    if (invalid) btn.setAttribute("aria-disabled", "true");
    else btn.removeAttribute("aria-disabled");
  });

  // Tarjetas de conexión visibles según el par. La tarjeta "única" de
  // un servicio aparece cuando el par la usa; las cuentas source/target
  // solo en los pares entre dos cuentas del mismo servicio (tt/ss).
  const show = (id, on) => ($(id).hidden = !on);
  const needs = (name) => meta.connect.includes(name);
  show("cardSpotify", needs("spotify"));
  show("cardYouTube", needs("ytmusic"));
  show("cardTidal", needs("tidal"));
  show("cardTidalSource", needs("tidalSource"));
  show("cardTidalTarget", needs("tidalTarget"));
  show("cardSpotifySource", needs("spotifySource"));
  show("cardSpotifyTarget", needs("spotifyTarget"));

  // Posiciona las tarjetas origen y destino en el grid horizontal
  meta.connect.forEach((name, idx) => {
    const s = SERVICES[name];
    if (s && $(s.card)) {
      $(s.card).style.gridColumn = idx === 0 ? "1" : "3";
      $(s.card).style.gridRow = "1";
    }
  });

  const sub = document.querySelector(".titlebar__sub");
  if (sub) sub.textContent = meta.label;

  $("chipSpotify").hidden = !meta.connect.includes("spotify") && !meta.connect.includes("spotifySource");
  $("chipYouTube").hidden = !meta.connect.includes("ytmusic");
  $("chipTidal").hidden = !meta.connect.includes("tidal") && !meta.connect.includes("tidalSource");

  $("connectSub").textContent = meta.connectSub;
  $("stepperLabel2").textContent = meta.step2;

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

/* Rutas que usan el selector de cuenta origen/destino (tt/ss) o el
   selector de una sola playlist de la cuenta única (ts/ty). */
function isAccountSourceRoute(route) {
  return route === "tt" || route === "ss" || route === "ts" || route === "ty";
}

/* Rutas que copian playlist a playlist por nombre (destino "nueva"). */
function isNameDestinationRoute(route) {
  return route === "ts" || route === "ys" || route === "ty" || route === "sy";
}

function needConnected() {
  const meta = ROUTES[state.route];
  const accountsOk = meta.connect.every((s) => state.connected[s]);
  if (!accountsOk) return false;
  // YouTube como destino exige la conexión MANUAL (request headers):
  // el OAuth oficial es de solo lectura y no puede crear playlists.
  if (meta.target === "ytmusic") {
    return state.ytmusicMode === "legacy";
  }
  return true;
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
  $("selectionSummary").hidden = isAccountSourceRoute(state.route) ? false : (REAL && state.route === "st" ? false : $("selectTools").hidden && state.selected.size === 0);
}

function reviewScopeReady() {
  if (isAccountSourceRoute(state.route)) {
    if ($("ttSourceSelect").value === "__custom__" && !state.ttSource.trim()) return false;
    if (isNameDestinationRoute(state.route)) {
      // ts/ty: destino por nombre obligatorio.
      return Boolean(state.playlistName.trim());
    }
    // tt/ss: destino favoritos o playlist existente no piden nombre;
    // solo "Crear playlist nueva…" (y la demo) lo exigen.
    if (REAL && state.ttTargetMode !== "new") return true;
    return Boolean(state.playlistName.trim());
  }
  if (REAL && state.route === "st") {
    if (state.stMode === "uri") return SyncRequest.isValidSpotifyUri(state.stUri.trim());
    if (state.stMode === "playlists") return state.selected.size > 0;
    if (state.stMode === "all" || state.stMode === "favorites") return true;
    return false;
  }
  if (state.route === "yt" || state.route === "ys" || state.route === "sy") {
    return state.selected.size > 0;
  }
  return state.selected.size > 0;
}

function updateDock() {
  renderSelectionSummary();
  const back = $("btnBack");
  const next = $("btnNext");
  const hint = $("dockHint");
  // F2a: el preview (analyze) solo vive en la pantalla de selección para la ruta yt real.
  const analyzeBtn = $("btnAnalyze");
  const isYtPreview = state.step === 2 && REAL && state.route === "yt";
  if (analyzeBtn) {
    analyzeBtn.hidden = !isYtPreview;
    if (isYtPreview) {
      analyzeBtn.disabled = state.selected.size === 0;
    }
  }

  if (state.step === 1) {
    back.hidden = true;
    next.hidden = false;
    next.textContent = "Continuar";
    const ytManualNeeded = ROUTES[state.route].target === "ytmusic" && state.ytmusicMode === "official";
    next.disabled = !needConnected();
    hint.textContent = ytManualNeeded
      ? "Las rutas hacia YouTube Music necesitan la conexión manual (request headers)"
      : needConnected()
        ? "Todo listo para continuar"
        : "Conecta las cuentas para continuar";
  } else if (state.step === 2) {
    back.hidden = false;
    next.hidden = false;
    next.textContent = "Continuar";
    if (isAccountSourceRoute(state.route)) {
      // Origen: sentinel de favoritos por defecto; si eligió "Otra
      // playlist…" debe escribir el nombre para poder continuar.
      const customActive = $("ttSourceSelect").value === "__custom__";
      const noSource = customActive && !state.ttSource.trim();
      const noName = (isNameDestinationRoute(state.route) || !REAL || state.ttTargetMode === "new") && !state.playlistName.trim();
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
pickerOptions.forEach((btn) => {
  btn.addEventListener("click", () => {
    const side = btn.dataset.pickerOption;
    const service = btn.dataset.service;
    const otherSide = side === "source" ? "target" : "source";
    const partner = pickerOptions.find(
      (b) => b.dataset.pickerOption === otherSide && b.classList.contains("is-selected")
    );
    const source = side === "source" ? service : partner ? partner.dataset.service : null;
    const target = side === "target" ? service : partner ? partner.dataset.service : null;
    const route = RouteModel.routeFor(source, target);
    if (route) selectRoute(route);
  });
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
    // después de la sync: releer las listas al volver a elegir.
    if (REAL && (state.route === "tt" || state.route === "ss" || state.route === "ts" || state.route === "ty")) invalidateTtLists();
    goTo(2);
  }
});

$("btnBack").addEventListener("click", () => {
  // En el paso 3 no hay "Volver" (oculto): Cancelar conserva los
  // resultados parciales y es el único camino de salida de la sync.
  if (state.step === 2) goTo(1);
});

$("btnShowResults").addEventListener("click", () => goTo(4));
