/* ============================================================
   Relay - sync-log.js
   Lógica pura del log de sincronización (módulo UMD dual):
   - limpieza de líneas del CLI (prefijos INFO/WARNING/ERROR/DEBUG),
   - parseo del tidal guard (estado + etiqueta para la UI).

   No toca DOM ni IPC: entra una línea, sale un valor.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.SyncLog = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* Limpieza de líneas del CLI real: quita el prefijo de nivel del
     logger y recorta. */
  function cleanLogLine(line) {
    return line.replace(/^\s*((INFO|WARNING|ERROR|DEBUG):[^:]+:)\s*/, "").trim();
  }

  /* Parseo de las líneas del guard adaptativo de Tidal: devuelve
     { state: "active" | "cooldown", label } o null si la línea no
     tiene relación. El resumen es terminal: el estado vuelve a
     "active" para que la UI no quede pulsando un cooldown viejo. */
  function parseTidalGuard(line) {
    if (/^Tidal request guard:/i.test(line)) {
      return { state: "active", label: "Protección adaptativa de Tidal activa" };
    }
    if (/Tidal rate limit:|Too many requests/i.test(line)) {
      return { state: "cooldown", label: "Tidal pidió una pausa · ajustando velocidad automáticamente" };
    }
    if (/Transient Tidal error:/i.test(line)) {
      return { state: "cooldown", label: "Conexión inestable · reintentando sin perder el progreso" };
    }
    const summary = line.match(
      /^Tidal request summary:\s*(\d+) requests,\s*(\d+) rate limits,\s*final\s*([\d.]+) req\/s/i
    );
    if (summary) {
      return {
        state: "active",
        label: Number(summary[2]) > 0
          ? `Protección Tidal · ${summary[1]} solicitudes · ${summary[2]} pausas · ${summary[3]}/s final`
          : `Protección Tidal · ${summary[1]} solicitudes · sin límites detectados`,
      };
    }
    return null;
  }

  return { cleanLogLine, parseTidalGuard };
});
