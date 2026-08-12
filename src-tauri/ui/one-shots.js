/* ============================================================
   Relay - one-shots.js
   Lógica pura de los modos one-shot (módulo UMD dual):
   reimport, analyze y share-favorites se capturan ANTES de
   resetear el estado, y la sync los consume para armar el
   payload. Recibe el estado por parámetro: no toca DOM ni
   globals — antes vivía en app-state.js sin tests.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.OneShots = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* Modos one-shot: capturarlos ANTES de resetear el estado (los botones
     los setean y la sync los consume para armar options). Devuelve lo
     capturado y deja el estado listo para la próxima corrida. */
  function captureSyncOneShots(state) {
    const reimportName = state.reimportName;
    const analyzeMode = state.ytMode === "analyze";
    const ytMode = state.ytMode; // G1: capturar el modo YT (string) antes del reset
    const shareFavorites = state.shareFavorites;
    state.reimportName = null;
    if (analyzeMode) state.ytMode = "sync";
    state.shareFavorites = false;
    state.lastJobKind = shareFavorites
      ? "favorites-export"
      : analyzeMode
        ? "analyze"
        : "sync";
    return { reimportName, ytMode, shareFavorites };
  }

  return { captureSyncOneShots };
});
