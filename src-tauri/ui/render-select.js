/* ============================================================
   Relay - render-select.js
   Pantalla 2: selección / configuración. Carga de listas de
   playlists (Spotify real, YouTube Music real, demo), selects de
   la ruta tt (origen/destino con listas reales de Tidal) y todos
   los listeners de la pantalla.

   Dependencias por globals: $, REDUCED, state, REAL, adapter,
   Selection, DemoData, PlaylistList, navigation (updateDock,
   goTo, startSync viene de render-sync).
   ============================================================ */

"use strict";

let ytListInFlight = false; // evita dobles listados concurrentes (doble click)

/* Rutas que usan el selector de cuenta origen/destino (tt/ss) o el
   selector de una sola playlist de la cuenta única (ts/ty). */
function isAccountSourceRoute(route) {
  return RouteModel.routeKind(route).accountSource;
}

/* Rutas cuyo destino es SIEMPRE una playlist por nombre. */
function isNameDestinationRoute(route) {
  return RouteModel.routeKind(route).nameDestination;
}

/* Rutas con lista de playlists seleccionable (multi-select). */
function isMultiSourceRoute(route) {
  return RouteModel.routeKind(route).multiSource;
}

/* Sentinel de favoritos del ORIGEN según el servicio de la cuenta. */
function sourceFavoritesValue(route) {
  return RouteModel.sourceSentinel(route);
}

/* ---------- Pantalla 2: selección / configuración ---------- */
function renderSelect() {
  $("selectTitle").textContent = ROUTES[state.route].selectTitle;
  $("selectSub").textContent = ROUTES[state.route].selectSub;
  $("stepperLabel2").textContent = ROUTES[state.route].step2;

  const accountSource = isAccountSourceRoute(state.route);
  const hasTarget = state.route === "tt" || state.route === "ss";
  // nameBlock: destino por nombre — siempre en ts/ys/ty/sy; solo en el
  // modo "Crear playlist nueva…" en tt/ss (tanto en real como en demo).
  $("nameBlock").hidden = hasTarget
    ? state.ttTargetMode !== "new"
    : !isNameDestinationRoute(state.route);
  $("realSpotifyBlock").hidden = !(REAL && state.route === "st");
  // F2b: el export single-account vive en la ruta tt real (usa .session.yml).
  $("shareFavoritesBlock").hidden = !(REAL && state.route === "tt");
  // F2c: el nombre opcional de destino vive en la ruta yt real.
  $("ytNameBlock").hidden = !(REAL && state.route === "yt");
  // El selector de playlists aparece en st (modo "Elegir playlists"),
  // yt, ys y sy; las rutas con selector de cuenta usan ttSourceBlock.
  const hideTools = accountSource || (REAL && state.route === "st" && state.stMode !== "playlists");
  $("selectTools").hidden = hideTools;
  $("playlistSearchWrap").hidden = hideTools;
  $("selectActions").hidden = hideTools;

  if (accountSource) {
    renderTtSelects();
    updateDock();
    return;
  }

  if (REAL && (state.route === "yt" || state.route === "ys")) {
    loadYtPlaylists();
    return;
  }

  if (REAL && state.route === "st" && state.stMode === "playlists") {
    loadSpotifyPlaylists();
    return;
  }

  if (REAL && state.route === "sy") {
    loadSpotifyPlaylists();
    return;
  }

  if (!REAL && !state.played) loadPlaylists();
}

/* ---------- Rutas con selector de cuenta: listas reales ---------- */

/* ¿Existe un <option> con ese value en el select? (los nombres de playlist
   pueden contener comillas: nada de selectores CSS interpolados). */
function ttSelectHasOption(select, value) {
  for (const opt of select.options) {
    if (opt.value === value) return true;
  }
  return false;
}

/* Value del select destino según el estado (favoritos por defecto; el
   destino de ss no tiene favoritos: cae en "Crear playlist nueva…"). */
function ttTargetSelectValue() {
  if (state.ttTargetMode === "new") return "__new__";
  if (state.ttTargetMode === "existing" && state.ttTargetName) {
    return state.ttTargetName;
  }
  if (state.route === "ss") return "__new__";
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
  const favValue = sourceFavoritesValue(state.route);
  if (state.ttSource && state.ttSource !== favValue) {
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
  sel.value = favValue;
  custom.value = "";
  custom.hidden = true;
}

/* Label del ítem favoritos del origen según el servicio. */
function favoritesOptionLabel(route, srcFav) {
  if (route === "ss") {
    const count = srcFav && srcFav.count ? ` (${srcFav.count.toLocaleString("es-ES")} canciones)` : "";
    return `Me gusta${count}`;
  }
  const count = srcFav && srcFav.count ? ` (${srcFav.count.toLocaleString("es-ES")} canciones)` : "";
  return `Mis favoritos${count}`;
}

/* Render del paso 2 de las rutas con selector de cuenta (tt: Tidal
   source/target; ss: Spotify source/target; ts/ty: cuenta única de
   Tidal + playlist destino por nombre). Demo: igual que antes (select
   estático de origen + input de nombre). Real: selects reales con las
   listas cargadas; sin listas se cargan (o se muestra el error). */
function renderTtSelects() {
  $("ttSourceBlock").hidden = false;
  const sel = $("ttSourceSelect");
  const custom = $("ttSourceCustom");
  const favValue = sourceFavoritesValue(state.route);
  const hasTarget = state.route === "tt" || state.route === "ss";

  if (!REAL) {
    $("ttTargetBlock").hidden = !hasTarget;
    $("nameBlock").hidden = hasTarget
      ? state.ttTargetMode !== "new"
      : !isNameDestinationRoute(state.route);
    $("nameHint").textContent =
      `Se copiarán ${DemoData.TIDAL_FAVORITES} favoritos. La playlist se crea o actualiza en cada sincronización.`;
    if (state.ttSource && state.ttSource !== favValue) {
      sel.value = "__custom__";
      custom.value = state.ttSource;
      custom.hidden = false;
    } else {
      sel.value = favValue;
      custom.value = "";
      custom.hidden = true;
    }
    return;
  }

  // ss: el destino por defecto es "Crear playlist nueva…" (el destino
  // nunca modifica favoritos); el modo "favorites" no existe en ese par.
  if (state.route === "ss" && state.ttTargetMode === "favorites") {
    state.ttTargetMode = "new";
    state.ttTargetName = "";
  }
  $("ttTargetBlock").hidden = !hasTarget;
  $("nameBlock").hidden = hasTarget
    ? state.ttTargetMode !== "new"
    : !isNameDestinationRoute(state.route);
  $("nameHint").textContent =
    "La playlist se crea nueva en la cuenta destino al sincronizar.";
  updateTtTargetHint();
  if (!state.ttSourcePlaylists || (hasTarget && !state.ttTargetPlaylists)) {
    // Sin listas aún: restaurar solo lo posible y disparar la carga.
    const tgtVal = ttTargetSelectValue();
    $("ttTargetSelect").value = ttSelectHasOption($("ttTargetSelect"), tgtVal)
      ? tgtVal
      : state.route === "ss" ? "__new__" : TT_SOURCE_FAVORITES;
    if (!state.ttListsError) loadAccountLists();
    return;
  }
  populateTtSelects();
  restoreTtSourceSelection();
  $("ttTargetSelect").value = ttTargetSelectValue();
  updateTtTargetHint();
}

/* Rellena los selects de origen/destino con las listas reales (favoritos
   primero, luego playlists, luego la opción manual). El destino de ss no
   ofrece "favoritos": solo playlists existentes o crear nueva. */
function populateTtSelects() {
  const src = $("ttSourceSelect");
  const tgt = $("ttTargetSelect");
  const srcFav = state.ttSourcePlaylists.find((p) => p.isFavorites);
  const favValue = sourceFavoritesValue(state.route);

  src.innerHTML = "";
  const favOpt = document.createElement("option");
  favOpt.value = favValue;
  favOpt.textContent = favoritesOptionLabel(state.route, srcFav);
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
  if (state.route !== "ss") {
    const favOptT = document.createElement("option");
    favOptT.value = TT_SOURCE_FAVORITES;
    favOptT.textContent = "Mis favoritos";
    tgt.appendChild(favOptT);
  }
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

/* Invalida la caché de listas: la próxima visita a la pantalla 2
   (o un loadAccountLists(force)) relee las playlists reales. Sin esto una
   playlist creada o renombrada en la cuenta destino no aparecería en el
   select hasta reiniciar la app. */
function invalidateTtLists() {
  state.ttSourcePlaylists = null;
  state.ttTargetPlaylists = null;
}

/* Cuentas reales a listar según la ruta:
   tt → Tidal source/target; ss → Spotify source/target;
   ts/ty → la cuenta única de Tidal (".session.yml"). */
function accountListCalls(route) {
  if (route === "ss") return [adapter.listSpotify("source"), adapter.listSpotify("target")];
  if (route === "ts" || route === "ty") return [adapter.listTidalPlaylists("single")];
  return [adapter.listTidalPlaylists("source"), adapter.listTidalPlaylists("target")];
}

/* Carga en paralelo las playlists reales de las cuentas de la copia.
   Al terminar puebla los selects; en error muestra la línea de reintento.
   Con force=true ignora la caché (botón "Actualizar listas"). */
async function loadAccountLists(force) {
  if (state.ttListsLoading) return;
  if (force) invalidateTtLists();
  const hasTarget = state.route === "tt" || state.route === "ss";
  if (state.ttSourcePlaylists && (!hasTarget || state.ttTargetPlaylists)) return;
  state.ttListsLoading = true;
  state.ttListsError = false;
  const errEl = $("ttListsError");
  errEl.hidden = true;
  const label = state.route === "ss" ? "Spotify" : "Tidal";
  try {
    const results = await Promise.all(accountListCalls(state.route));
    const [srcRes, tgtRes] = results;
    if (!srcRes.ok) throw new Error(srcRes.error || "no se pudo listar la cuenta origen");
    state.ttSourcePlaylists = srcRes.items;
    if (hasTarget) {
      if (!tgtRes.ok) throw new Error(tgtRes.error || "no se pudo listar la cuenta destino");
      state.ttTargetPlaylists = tgtRes.items;
    } else {
      state.ttTargetPlaylists = null;
    }
    populateTtSelects();
    restoreTtSourceSelection();
    $("ttTargetSelect").value = ttTargetSelectValue();
    updateTtTargetHint();
  } catch (e) {
    state.ttListsError = true;
    errEl.hidden = false;
    $("ttListsErrorText").textContent =
      (e && e.message)
        ? `No se pudieron cargar tus playlists de ${label}: ${e.message}`
        : `No se pudieron cargar tus playlists de ${label}. Revisa la conexión de las cuentas o vuelve a conectarlas.`;
  } finally {
    state.ttListsLoading = false;
    updateDock();
  }
}

/* ---------- Loaders de listas de playlists ---------- */

/* Lista real de playlists de Spotify (ruta st, modo "Elegir playlists",
   F1b): espejo de loadYtPlaylists pero sin la pseudo-playlist de favoritos
   (los liked songs de Spotify se sincronizan aparte). */
async function loadSpotifyPlaylists() {
  const skeleton = $("playlistSkeleton");
  const list = $("playlistList");
  const actions = $("selectActions");
  const error = $("playlistError");
  const empty = $("playlistEmpty");
  const searchWrap = $("playlistSearchWrap");
  const searchInput = $("playlistSearchInput");
  const searchEmpty = $("playlistSearchEmpty");
  skeleton.hidden = false;
  list.hidden = true;
  actions.hidden = true;
  if (searchWrap) searchWrap.hidden = true;
  if (searchInput) searchInput.value = "";
  if (searchEmpty) searchEmpty.hidden = true;
  error.hidden = true;
  empty.hidden = true;

  let res;
  try {
    res = await adapter.listSpotify();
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
  if (searchWrap) searchWrap.hidden = false;
  list.innerHTML = "";
  state.selected = new Set();

  res.items.forEach((p) => {
    const { li, cb } = PlaylistList.createPlaylistItem(p, {
      label: p.name,
      checked: res.items.length <= 8,
      showStar: false,
      onToggle: togglePlaylist,
    });
    if (cb.checked) state.selected.add(p.id);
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
  const searchWrap = $("playlistSearchWrap");
  const searchInput = $("playlistSearchInput");
  const searchEmpty = $("playlistSearchEmpty");
  skeleton.hidden = false;
  list.hidden = true;
  actions.hidden = true;
  if (searchWrap) searchWrap.hidden = true;
  if (searchInput) searchInput.value = "";
  if (searchEmpty) searchEmpty.hidden = true;
  error.hidden = true;
  empty.hidden = true;

  let res;
  try {
    res = await adapter.listYtPlaylists();
  } catch {
    ytListInFlight = false;
    skeleton.hidden = true;
    error.hidden = false;
    $("selectSub").textContent =
      "No se pudieron cargar tus playlists de YouTube Music. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    return;
  }
  ytListInFlight = false;
  skeleton.hidden = true;

  if (!res.ok) {
    error.hidden = false;
    $("selectSub").textContent =
      "No se pudieron cargar tus playlists de YouTube Music. Vuelve a conectar la cuenta o revisa tu conexión.";
    updateDock();
    return;
  }

  const items = res.items || [];
  if (items.length === 0) {
    empty.hidden = false;
    state.selected = new Set();
    updateDock();
    return;
  }

  list.hidden = false;
  actions.hidden = false;
  if (searchWrap) searchWrap.hidden = false;
  list.innerHTML = "";
  state.selected = new Set();

  const favItem = { id: YT_LIKES_PLAYLIST_ID, name: "Canciones que te gustan", count: 0, liked: true };
  const allItems = [favItem, ...items];

  allItems.forEach((p) => {
    const { li, cb } = PlaylistList.createPlaylistItem(p, {
      label: p.name,
      checked: p.id === YT_LIKES_PLAYLIST_ID || items.length <= 4,
      showStar: Boolean(p.liked),
      onToggle: togglePlaylist,
    });
    if (cb.checked) state.selected.add(p.id);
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
  const searchWrap = $("playlistSearchWrap");
  const searchInput = $("playlistSearchInput");
  const searchEmpty = $("playlistSearchEmpty");

  setTimeout(() => {
    skeleton.hidden = true;
    error.hidden = true;
    empty.hidden = true;
    list.hidden = false;
    actions.hidden = false;
    if (searchWrap) searchWrap.hidden = false;
    if (searchInput) searchInput.value = "";
    if (searchEmpty) searchEmpty.hidden = true;

    list.innerHTML = "";
    Selection.playlistDataFor(state.route, DemoData).forEach((p) => {
      const { li, cb } = PlaylistList.createPlaylistItem(p, {
        label: p.name,
        checked: true,
        showStar: Boolean(p.liked),
        onToggle: togglePlaylist,
      });
      state.selected.add(p.id);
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

/* ---------- Listeners de la pantalla 2 ---------- */

$("btnSelectAll").addEventListener("click", () => {
  document.querySelectorAll("#playlistList input[type=checkbox]").forEach((cb) => {
    const li = cb.closest(".playlist-item");
    if (!li || !li.hidden) {
      cb.checked = true;
      state.selected.add(cb.id.replace("pl-", ""));
    }
  });
  updateDock();
});

$("btnSelectNone").addEventListener("click", () => {
  document.querySelectorAll("#playlistList input[type=checkbox]").forEach((cb) => {
    const li = cb.closest(".playlist-item");
    if (!li || !li.hidden) {
      cb.checked = false;
      state.selected.delete(cb.id.replace("pl-", ""));
    }
  });
  updateDock();
});

/* Buscador de playlists en tiempo real */
const searchInputEl = $("playlistSearchInput");
if (searchInputEl) {
  searchInputEl.addEventListener("input", (e) => {
    const query = (e.target.value || "").trim().toLowerCase();
    const items = document.querySelectorAll("#playlistList .playlist-item");
    let matchCount = 0;
    items.forEach((li) => {
      const nameEl = li.querySelector(".playlist-item__name");
      const name = nameEl ? nameEl.textContent.toLowerCase() : "";
      const match = !query || name.includes(query);
      li.hidden = !match;
      if (match) matchCount++;
    });
    const emptyEl = $("playlistSearchEmpty");
    if (emptyEl) {
      emptyEl.hidden = matchCount > 0 || items.length === 0;
    }
  });
}

$("btnRetryPlaylists").addEventListener("click", () => {
  if (REAL && (state.route === "yt" || state.route === "ys")) {
    loadYtPlaylists();
  } else if (REAL && state.route === "st" && state.stMode === "playlists") {
    loadSpotifyPlaylists();
  } else if (REAL && state.route === "sy") {
    loadSpotifyPlaylists();
  } else {
    state.played = false;
    loadPlaylists();
  }
});

$("playlistName").addEventListener("input", (e) => {
  state.playlistName = e.target.value;
  updateDock();
});

/* Origen de la copia (tt): favoritos (default), o "Otra playlist…" que
   revela el input para escribir el nombre a mano. */
$("ttSourceSelect").addEventListener("change", (e) => {
  const custom = $("ttSourceCustom");
  const favValue = sourceFavoritesValue(state.route);
  if (e.target.value === "__custom__") {
    custom.hidden = false;
    custom.value = state.ttSource && state.ttSource !== favValue ? state.ttSource : "";
    state.ttSource = custom.value.trim();
    custom.focus();
  } else {
    custom.hidden = true;
    custom.value = "";
    state.ttSource = favValue;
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
  $("nameBlock").hidden = state.ttTargetMode !== "new";
  updateTtTargetHint();
  updateDock();
});

/* Reintento de la carga de listas tras un error (real). */
$("btnRetryTtLists").addEventListener("click", () => {
  if (REAL && isAccountSourceRoute(state.route)) loadAccountLists(true);
});

/* Refresco manual de las listas (real): una playlist creada o
   renombrada en la cuenta destino se ve sin reiniciar la app. */
$("btnRefreshTtLists").addEventListener("click", () => {
  if (!REAL || !isAccountSourceRoute(state.route) || state.ttListsLoading) return;
  const btn = $("btnRefreshTtLists");
  const prev = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Actualizando…";
  loadAccountLists(true).then(() => {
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
