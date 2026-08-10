/* ============================================================
   Relay - summary-parser.js
   Parseo puro del contrato SUMMARY <json> (design D2 / REQ-004)
   + acumulación por playlist (D5, REQ-103).

   Separado de app.js a propósito: este módulo no toca el DOM, así
   que se puede verificar con node sin harness de UI. En el navegador
   expone window.SummaryParser.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.SummaryParser = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  // [^\r\n]+ en vez de .+ : el módulo es verificable con node, y un
  // consumidor directo puede pasar líneas con terminación \r\n.
  const SUMMARY_RE = /^SUMMARY ([^\r\n]+)\r?$/;
  const BANNER_RE = /^\[(\d+)\/(\d+)\]\r?$/;
  // Fallback legacy (CLIs antiguos sin SUMMARY): los mismos regex que
  // app.js usaba, ahora convertidos al mismo modelo de buckets (D4).
  const ANALYZE_RE = /Analyzed \d+ tracks in [\d.]+s?: (\d+) matched, (\d+) not found/;
  const SYNCED_RE = /Synced to Tidal playlist '.*?': (\d+)\/(\d+) tracks added/;

  /* ---------- Contrato SUMMARY (D2) ---------- */
  function parseSummaryLine(line) {
    const m = SUMMARY_RE.exec(line);
    if (!m) return null;
    try {
      return JSON.parse(m[1]);
    } catch {
      return null;
    }
  }

  /* ---------- Estado acumulador ---------- */
  function createStats() {
    return {
      jobs: {}, // bucket por playlist: currentJob -> {matched,total,not_found,rate,status}
      currentJob: 0, // bucket del job en curso (lo cambia el banner [i/N])
      matched: 0,
      total: 0,
      not_found: 0,
      rate: 0,
      status: null, // último status del SUMMARY (ok|cancelled|error)
      playlists: 0,
    };
  }

  function _recompute(stats) {
    let matched = 0;
    let total = 0;
    let not_found = 0;
    let elapsed = 0;
    let complete = true;
    const keys = Object.keys(stats.jobs);
    for (const key of keys) {
      const job = stats.jobs[key];
      matched += job.matched;
      total += job.total;
      not_found += job.not_found;
      if (job.matched > 0) {
        if (job.rate > 0) elapsed += job.matched / job.rate;
        else complete = false; // un job sin rate invalida la mezcla
      }
    }
    stats.matched = matched;
    stats.total = total;
    stats.not_found = not_found;
    stats.rate = complete && elapsed > 0 ? matched / elapsed : 0;
    stats.playlists = keys.length;
  }

  /* Reemplaza el bucket del job actual (nunca acumula entre jobs: un
     SUMMARY nuevo pisa los números de esa playlist — D5). */
  function applySummary(stats, payload) {
    if (!payload || typeof payload !== "object") return false;
    stats.jobs[stats.currentJob] = {
      matched: Number(payload.matched) || 0,
      total: Number(payload.total) || 0,
      not_found: Number(payload.not_found) || 0,
      rate: Number(payload.rate) || 0,
      status: payload.status || "ok",
    };
    stats.status = payload.status || "ok";
    _recompute(stats);
    return true;
  }

  /* Fallback legacy: convierte las líneas de los formatters viejos al
     mismo payload del SUMMARY (REQ-101: "legacy regex fallback only"). */
  function legacyPayload(line) {
    const a = ANALYZE_RE.exec(line);
    if (a) {
      const matched = parseInt(a[1], 10);
      const notFound = parseInt(a[2], 10);
      return { matched, total: matched + notFound, not_found: notFound, rate: 0, status: "ok" };
    }
    const s = SYNCED_RE.exec(line);
    if (s) {
      const matched = parseInt(s[1], 10);
      const total = parseInt(s[2], 10);
      return { matched, total, not_found: total - matched, rate: 0, status: "ok" };
    }
    return null;
  }

  /* Punto de entrada por línea: banner [i/N] -> bucket nuevo; SUMMARY
     primero; regex legacy sólo como fallback (D4). Devuelve true si la
     línea cambió el estado de stats. */
  function handleLine(stats, line) {
    if (!line) return false;
    const banner = BANNER_RE.exec(line);
    if (banner) {
      stats.currentJob = parseInt(banner[1], 10) - 1;
      return true;
    }
    const payload = parseSummaryLine(line);
    if (payload) return applySummary(stats, payload);
    const legacy = legacyPayload(line);
    if (legacy) return applySummary(stats, legacy);
    return false;
  }

  /* Porcentaje del anillo; nunca supera 100 (REQ-103). */
  function progressPct(stats) {
    if (!stats || !stats.total) return 0;
    return Math.min(100, Math.round((stats.matched / stats.total) * 100));
  }

  /* Distingue cancel de fallo (D6 / REQ-104): un resumen con status
     "cancelled" (cancelación limpia del CLI) o un exit fallido tras
     pedir cancelación NUNCA debe renderizarse como "falló (código null)". */
  function resolveExitStatus(stats, res, cancelRequested) {
    if (stats && stats.status === "cancelled") return "cancelled";
    if (res && !res.ok && cancelRequested) return "cancelled";
    if (stats && stats.status === "error") return "error";
    if (res && !res.ok) return "error";
    return "ok";
  }

  return {
    parseSummaryLine,
    createStats,
    handleLine,
    applySummary,
    progressPct,
    resolveExitStatus,
  };
});
