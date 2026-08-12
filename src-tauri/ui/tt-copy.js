/* ============================================================
   Relay - tt-copy.js
   Constante compartida del flujo Tidal → Tidal: el sentinel de
   favoritos, la misma string que usa el servicio backend
   (FAVORITES_SENTINEL). Las funciones de args/sesiones que este
   módulo tenía fueron portadas al shell Rust (src-tauri/src/
   tidal.rs) y eliminadas de la UI.

   Módulo puro, UMD dual: navegador (window.TidalCopy) y Node.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.TidalCopy = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  // La misma string que usa el servicio backend (FAVORITES_SENTINEL).
  const FAVORITES_SENTINEL = "Favorites / Tracks";

  return { FAVORITES_SENTINEL };
});
