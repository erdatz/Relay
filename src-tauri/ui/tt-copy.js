/* ============================================================
   Relay - tt-copy.js
   Constantes compartidas de los flujos entre cuentas (Tidal →
   Tidal y Spotify → Spotify): los sentinels de favoritos, las
   mismas strings que usan los servicios backend. Las funciones
   de args/sesiones que este módulo tenía fueron portadas al
   shell Rust (src-tauri/src/tidal.rs, src-tauri/src/spotify.rs)
   y eliminadas de la UI.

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
  // La misma string que usa el servicio backend (SPOTIFY_LIKED_SENTINEL).
  const SPOTIFY_LIKED_SENTINEL = "Liked Songs";
  // YouTube Music expresa "Me gusta" como una playlist especial (LM).
  const YT_LIKED_ID = "LM";

  return { FAVORITES_SENTINEL, SPOTIFY_LIKED_SENTINEL, YT_LIKED_ID };
});
