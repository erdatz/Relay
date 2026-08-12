/* ============================================================
   Relay - format.js
   Formato de tiempo de la UI (módulo puro, UMD dual: navegador
   como script clásico y Node para vitest).
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.Format = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* Duración en segundos -> "N s" o "N m SS s" (mismo formato que
     la UI usaba en resultados y log). */
  function fmtTime(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.round(sec % 60);
    return m > 0 ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
  }

  /* Hora local HH:MM:SS (timestamp de las líneas del log). */
  function now() {
    const d = new Date();
    return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
  }

  return { fmtTime, now };
});
