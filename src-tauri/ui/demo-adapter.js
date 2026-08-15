/* ============================================================
   Relay - demo-adapter.js
   Implementación demo del seam "Adapter de Relay": misma interfaz
   que relay-adapter.js (modo real) pero con datos de ejemplo y
   sin shell. La usa la UI cuando no hay window.relay (prototipo
   web sin backend Tauri).

   Este adapter es transporte/datos: no toca DOM. Las simulaciones
   visuales del modo demo viven en los módulos de render.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.DemoAdapter = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  function createDemoAdapter({ demoData, favoritesSentinel, reduced = false } = {}) {
    const authDelay = reduced ? 100 : 1300;
    const oauthDelay = reduced ? 0 : 450;
    const noopUnsubscribe = () => () => {};

    const win = typeof window !== "undefined" ? window : globalThis;

    return {
      mode: "demo",

      // Entorno: sin shell, no hay diagnóstico real.
      envCheck: () => Promise.resolve(null),

      // Autenticación simulada
      authStart: () =>
        new Promise((resolve) => setTimeout(() => resolve({ ok: true }), authDelay)),
      authLogout: () => Promise.resolve({ ok: true, removed: [] }),
      spotifyConfigure: () => Promise.resolve({ ok: true }),
      onAuthLine: noopUnsubscribe,

      // YouTube: OAuth simulado
      ytmusicOAuthStart: () =>
        new Promise((resolve) => setTimeout(() => resolve({ ok: true, label: "Cuenta de prueba" }), oauthDelay)),
      ytmusicOAuthCancel: () => Promise.resolve({ ok: true }),
      ytmusicLoginStart: () =>
        new Promise((resolve) => setTimeout(() => resolve({ ok: true, label: "Cuenta de prueba" }), oauthDelay)),
      ytmusicLoginCancel: () => Promise.resolve({ ok: true }),
      ytmusicSetup: () => Promise.resolve({ ok: true }),

      openExternal: (url) => {
        if (win.open) win.open(url, "_blank");
        return Promise.resolve();
      },

      // Sincronización: el demo la simula en el renderer, no acá.
      syncStart: () => Promise.resolve({ ok: true }),
      syncCancel: () => Promise.resolve({ ok: true }),
      onSyncLine: noopUnsubscribe,
      onSyncExit: noopUnsubscribe,

      // Exportación simulada
      exportOpen: () => Promise.resolve(),
      readNotFound: () => Promise.resolve({ lines: [] }),

      // Listados con datos de ejemplo (account: source/target/single —
      // el demo devuelve las mismas listas para cualquier cuenta).
      listYtmusic: () => Promise.resolve({ ok: true, items: demoData.PLAYLISTS_YT }),
      listSpotify: () => Promise.resolve({ ok: true, items: demoData.PLAYLISTS_SPOTIFY }),
      listTidalPlaylists: () =>
        Promise.resolve({
          ok: true,
          items: [
            { isFavorites: true, count: demoData.TIDAL_FAVORITES },
            ...(demoData.PLAYLISTS_TIDAL || []).filter((p) => !p.isFavorites),
          ],
        }),

      // Ventana: no hay ventana nativa en el prototipo.
      winMinimize: () => Promise.resolve(),
      winMaximize: () => Promise.resolve(),
      winClose: () => Promise.resolve(),
    };
  }

  return { createDemoAdapter };
});
