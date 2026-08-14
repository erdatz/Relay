/* ============================================================
   Relay - render-sync.js
   Pantalla 3: sincronización. Log acotado, anillo de progreso,
   stats en vivo, guard de Tidal, el flujo real sobre el seam
   adapter (líneas y exit por canales) y la simulación demo.

   Dependencias por globals: $, REDUCED, state, REAL, adapter,
   Format, SyncLog, SyncRequest, SummaryParser, Selection,
   DemoData, TT_SOURCE_FAVORITES, ROUTES, navigation (goTo,
   updateDock), app-state (captureSyncOneShots), render-select
   (invalidateTtLists).
   ============================================================ */

"use strict";

const RING_C = 490.1; // 2 * PI * 78

let currentExitHandler = null; // handleSyncExit del sync en curso (para fallbacks)
let cancelFallbackTimer = null; // timer de seguridad de la cancelación

function addLog(msg, kind) {
  const log = $("syncLog");
  const line = document.createElement("div");
  line.className = "log__line" + (kind ? " log__line--" + kind : "");
  const t = document.createElement("span");
  t.className = "log__t";
  t.textContent = Format.now();
  const m = document.createElement("span");
  m.className = "log__m";
  m.textContent = msg;
  line.append(t, m);
  log.appendChild(line);
  // Registro acotado: una sync muy verbosa no debe crecer el DOM sin límite.
  while (log.children.length > 500) log.removeChild(log.firstChild);
  if (!log.hidden) log.scrollTop = log.scrollHeight;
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

/* Estado visual del guard adaptativo de Tidal según la línea; el parseo
   vive en sync-log.js (módulo puro testeado). */
function updateTidalGuardStatus(line) {
  const parsed = SyncLog.parseTidalGuard(line);
  if (!parsed) return;
  const guard = $("tidalGuard");
  guard.hidden = false;
  guard.dataset.state = parsed.state;
  $("tidalGuardText").textContent = parsed.label;
}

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
  $("statMissing").classList.toggle("stat__value--warn", s.not_found > 0);
  $("statRate").textContent = s.rate ? s.rate.toFixed(1) + "/s" : "—";
}

/* Sync real */
async function startSyncReal(route) {
  // Un timer de cancelación viejo no debe disparar sobre la sync nueva.
  if (cancelFallbackTimer) {
    clearTimeout(cancelFallbackTimer);
    cancelFallbackTimer = null;
  }
  state.realStats = SummaryParser.createStats();
  state.cancelRequested = false;

  // Modos one-shot: la captura y el reseteo viven en one-shots.js (módulo puro).
  const { reimportName, ytMode, shareFavorites } = OneShots.captureSyncOneShots(state);

  $("btnCancelSync").hidden = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "En vivo";
  $("ringCount").textContent = "preparando la sincronización";
  $("ringBar").style.strokeDashoffset = String(RING_C * 0.63);
  $("ring").classList.add("is-live");
  $("ring").classList.remove("is-warn");
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statMissing").classList.remove("stat__value--warn");
  $("statRate").textContent = "—";
  $("tidalGuard").hidden = true;
  $("tidalGuard").dataset.state = "active";
  $("syncLog").innerHTML = "";
  setLogExpanded(false);
  const analyzing = ytMode === "analyze" && route === "yt";
  $("syncTitle").textContent = analyzing ? "Analizando" : "Sincronizando";
  $("syncSub").textContent = analyzing
    ? "Buscando coincidencias en Tidal — no se modifica tu biblioteca"
    : ROUTES[route].syncSub;

  const options = SyncRequest.buildSyncOptions({
    route,
    reimportName,
    ytMode,
    shareFavorites,
    stMode: state.stMode,
    stUri: state.stUri,
    selected: state.selected,
    ytTargetName: $("ytTargetName").value,
    shareFavoritesName: $("shareFavoritesName").value,
    ttSource: state.ttSource,
    ttTargetMode: state.ttTargetMode,
    ttTargetName: state.ttTargetName,
    playlistName: state.playlistName,
    favoritesSentinel: TT_SOURCE_FAVORITES,
  });

  const offLine = adapter.onSyncLine((line) => {
    const clean = SyncLog.cleanLogLine(line);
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

    // Fallback: si el CLI mandó el SUMMARY dentro de sync:exit (el shell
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

  const offExit = adapter.onSyncExit(handleSyncExit);
  currentExitHandler = handleSyncExit;

  let res = null;
  try {
    res = await adapter.syncStart({ route, options });
  } catch (err) {
    res = { ok: false, error: (err && err.message) ? err.message : String(err) };
  }

  // Defensa: si el shell rechaza ANTES de iniciar (modo desconocido,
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
  const total = Selection.routeTotal({
    route,
    selected: state.selected,
    demoData: DemoData,
    demoFavorites: DemoData.TIDAL_FAVORITES,
  });
  const speed = route === "tt" ? 150 : 55;

  $("btnCancelSync").hidden = false;
  $("btnCancelSync").disabled = false;
  $("btnShowResults").hidden = true;
  $("ringPct").textContent = "0%";
  $("ringCount").textContent = `0 / ${total} pistas`;
  $("ringBar").style.strokeDashoffset = String(RING_C);
  $("statMatched").textContent = "0";
  $("statMissing").textContent = "0";
  $("statMissing").classList.remove("stat__value--warn");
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
    $("statMissing").classList.toggle("stat__value--warn", missing > 0);
    $("statRate").textContent = speed + "/s";

    const milestones = route === "tt"
      ? [{ name: state.playlistName, count: total }]
      : Selection.selectedPlaylists({ route, selected: state.selected, demoData: DemoData })
          .reduce((acc, p) => {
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

/* ---------- Listeners del paso 3 ---------- */

$("btnLogToggle").addEventListener("click", () => {
  setLogExpanded($("syncLog").hidden);
});

$("btnCancelSync").addEventListener("click", () => {
  if (REAL) {
    if (state.cancelRequested) return; // ya se está cancelando
    state.cancelRequested = true; // marca la cancelación ANTES de matar (D6)
    adapter.syncCancel().catch(() => {});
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
