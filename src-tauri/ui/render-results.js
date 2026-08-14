/* ============================================================
   Relay - render-results.js
   Pantalla 4: resultados. Estado derivado del SUMMARY (summary-
   parser), listas de no encontradas (adapter.readNotFound o datos
   demo), reimport (ruta st) y exportación.

   Dependencias por globals: $, state, REAL, adapter, Format,
   Selection, DemoData, SummaryParser, navigation (goTo),
   render-select (invalidateTtLists no se usa acá).
   ============================================================ */

"use strict";

/* Nombres legibles de los servicios para los textos de resultados. */
const SERVICE_LABELS = { spotify: "Spotify", ytmusic: "YouTube Music", tidal: "Tidal" };

function renderResults() {
  if (REAL) renderResultsReal();
  else renderResultsDemo();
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

function setMissingCount(total, shown) {
  $("missingCount").textContent = total > shown
    ? `Mostrando ${shown} de ${total}`
    : `${total} ${total === 1 ? "canción" : "canciones"}`;
}

function renderResultsDemo() {
  const route = state.route;
  const total = Selection.routeTotal({
    route,
    selected: state.selected,
    demoData: DemoData,
    demoFavorites: DemoData.TIDAL_FAVORITES,
  });
  const speed = route === "tt" ? 150 : 55;
  const isCopy = route === "tt" || route === "ss";
  const matched = isCopy ? total : Math.floor(total * 0.965);
  const missing = total - matched;
  const cancelled = state.cancelRequested && !state.syncDone;
  setResultState(cancelled ? "cancelled" : (missing > 0 ? "completed-with-issues" : "completed"), cancelled
    ? "La sincronización se canceló antes de terminar."
    : missing > 0 ? `${matched} encontradas y ${missing} no encontradas.` : "Todas las pistas seleccionadas se copiaron.");

  $("resultHeroLabel").textContent = isCopy ? `favoritos en ${SERVICE_LABELS[ROUTES[route].target]}` : `pistas en ${SERVICE_LABELS[ROUTES[route].target]}`;
  $("resultBig").textContent = `${matched} / ${total}`;

  $("resultLabelPlaylists").textContent = isCopy ? "Favoritos" : "Playlists creadas";
  $("resultPlaylists").textContent = isCopy ? String(total) : String(Selection.selectedPlaylists({ route, selected: state.selected, demoData: DemoData }).length);
  $("resultLabelMissing").textContent = isCopy ? "Copiadas" : "No encontradas";
  $("resultMissing").textContent = isCopy ? String(total) : String(missing);
  $("resultMissing").classList.toggle("stat__value--warn", !isCopy && missing > 0);
  $("resultTime").textContent = Format.fmtTime(state.syncElapsed || total / speed);
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = speed + "/s";
  $("resultLabelRate").textContent = isCopy ? "Copiadas por segundo" : "Velocidad media";

  if (isCopy) {
    $("ttBlock").hidden = false;
    $("missingBlock").hidden = true;
    $("ttPlaylistName").textContent = Selection.ttTargetLabel({
      real: REAL,
      ttTargetMode: state.ttTargetMode,
      ttTargetName: state.ttTargetName,
      playlistName: state.playlistName,
    });
    return;
  }

  $("ttBlock").hidden = true;
  $("missingBlock").hidden = missing === 0;
  const list = $("missingList");
  list.innerHTML = "";
  const shown = Math.min(missing, DemoData.MISSING_SONGS.length);
  setMissingCount(missing, shown);
  DemoData.MISSING_SONGS.slice(0, shown).forEach((m) => {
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
  const isCopy = (route === "tt" || route === "ss") && state.lastJobKind !== "favorites-export";
  const s = state.realStats;
  const missing = s.not_found;
  const elapsed = state.lastExit && typeof state.lastExit.elapsed === "number"
    ? state.lastExit.elapsed
    : 0;
  const status = SummaryParser.deriveResultsStatus({
    lastStatus: state.lastStatus,
    statsStatus: s.status,
    exitOk: state.lastExit ? state.lastExit.ok : true,
    missing,
  });
  // total del SUMMARY = pistas NUEVAS; el hero muestra el total real de la
  // playlist origen (nuevas + ya existentes omitidas por dedup).
  const sourceTotal = s.total + s.skipped;
  setResultState(status, status === "cancelled"
    ? "La sincronización se canceló; se muestran los resultados parciales."
    : status === "failed"
      ? "La sincronización no terminó. Revisa el registro y vuelve a intentarlo."
      : isCopy
        ? (s.skipped > 0
            ? `${s.matched} copiadas, ${s.skipped} ya existentes${missing > 0 ? `, ${missing} no se pudieron copiar` : ""}.`
            : missing > 0 ? `${s.matched} copiadas y ${missing} no se pudieron copiar.` : "Todas las pistas se copiaron.")
        : missing > 0 ? `${s.matched} encontradas y ${missing} no encontradas.` : "Todas las pistas procesadas se copiaron.");

  $("resultHeroLabel").textContent = isCopy ? "canciones en la cuenta destino" : `pistas en ${SERVICE_LABELS[ROUTES[route].target]}`;
  // Rutas de copia: el hero más compacto deja ver la lista de no copiadas sin scroll.
  $("resultHero").classList.toggle("result-hero--compact", isCopy);
  $("resultBig").textContent = s.total ? `${s.matched} / ${sourceTotal}` : "Sin datos";

  $("resultLabelPlaylists").textContent = isCopy ? "Copiadas" : "Playlists sincronizadas";
  $("resultPlaylists").textContent = isCopy ? (s.total ? String(s.matched) : "Sin datos") : String(s.playlists);
  $("resultLabelMissing").textContent = isCopy ? "Ya existentes" : "No encontradas";
  $("resultMissing").textContent = isCopy
    ? (s.total ? String(s.skipped) : "Sin datos")
    : (s.total ? String(missing) : "Sin datos");
  $("resultMissing").classList.toggle("stat__value--warn", !isCopy && missing > 0);
  $("resultTime").textContent = elapsed ? Format.fmtTime(elapsed) : "No disponible";
  $("resultLabelTime").textContent = "Tiempo total";
  $("resultRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "No disponible";
  $("resultLabelRate").textContent = isCopy ? "Copiadas por segundo" : "Velocidad media";

  if (isCopy) {
    $("ttBlock").hidden = false;
    // Las pistas que no se pudieron copiar van ANTES de "Tu playlist":
    // es la información que el usuario busca al abrir resultados.
    const ttEl = $("ttBlock");
    const missingEl = $("missingBlock");
    if (ttEl.nextElementSibling === missingEl) {
      missingEl.parentNode.insertBefore(missingEl, ttEl);
    }
    $("ttPlaylistName").textContent = Selection.ttTargetLabel({
      real: REAL,
      ttTargetMode: state.ttTargetMode,
      ttTargetName: state.ttTargetName,
      playlistName: state.playlistName,
    });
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
    res = await adapter.readNotFound();
  } catch {
    res = { lines: [] };
  }
  const list = $("missingList");
  list.innerHTML = "";

  // El bridge actual abre el archivo más reciente; no distingue formatos.
  $("missingTitle").textContent = `No encontradas en ${SERVICE_LABELS[ROUTES[route].target]}`;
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
    adapter.exportOpen().catch(() => {});
    return;
  }
  const csv = DemoData.MISSING_SONGS.map((m) => `"${m.song}","${m.artist}"`).join("\n");
  download("no-encontradas.csv", "song,artist\n" + csv + "\n");
});

$("btnExportTxt").addEventListener("click", () => {
  if (REAL) {
    adapter.exportOpen().catch(() => {});
    return;
  }
  const txt = DemoData.MISSING_SONGS.map((m) => `${m.song} - ${m.artist}`).join("\n");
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
