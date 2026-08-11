/* ============================================================
   Relay - relay-adapter.js (reemplazo de electron/preload.js)
   Expone window.relay con la MISMA API que el preload de Electron,
   pero sobre el puente de Tauri v2 (window.__TAURI__).
   El renderer detecta el shell real con window.relay; sin él,
   corre el modo demo del prototipo web.
   ============================================================ */

"use strict";

(function () {
  const T = window.__TAURI__;
  if (!T || !T.core) return; // sin shell Tauri: modo demo

  const { invoke } = T.core;
  const { listen } = T.event;
  const { getCurrentWindow } = T.window;

  // Suscripción con devolución del unsubscribe (igual contrato que el preload).
  function onEvent(channel, cb) {
    let unlisten = null;
    let cancelled = false;
    listen(channel, (event) => {
      if (!cancelled) cb(event.payload);
    }).then((fn) => {
      if (cancelled) fn();
      else unlisten = fn;
    });
    return () => {
      cancelled = true;
      if (unlisten) unlisten();
    };
  }

  window.relay = {
    // Entorno
    envCheck: () => invoke("env_check"),

    // Autenticación
    authStart: (service, options) => invoke("auth_start", { service, options }),
    authLogout: (service, options) => invoke("auth_logout", { service, options }),
    onAuthLine: (cb) => onEvent("auth:line", cb),

    // YouTube: OAuth Desktop oficial (el renderer nunca recibe tokens)
    ytmusicOAuthStart: () => invoke("ytmusic_oauth_start"),
    ytmusicOAuthCancel: () => invoke("ytmusic_oauth_cancel"),

    // Compatibilidad avanzada por headers del navegador
    ytmusicSetup: (headersRaw) => invoke("ytmusic_setup", { headersRaw }),

    // Enlaces externos permitidos (solo music.youtube.com)
    openExternal: (url) => invoke("open_external", { url }),

    // Sincronización
    syncStart: (req) => invoke("sync_start", { req }),
    syncCancel: () => invoke("sync_cancel"),
    onSyncLine: (cb) => onEvent("sync:line", cb),
    onSyncExit: (cb) => onEvent("sync:exit", cb),

    // Exportación
    exportOpen: () => invoke("export_open"),
    readNotFound: () => invoke("files_not_found"),

    // Listado real de playlists
    listYtmusic: () => invoke("list_ytmusic"),
    listSpotify: () => invoke("list_spotify"),
    listTidalPlaylists: (account) => invoke("list_tidal_playlists", { account }),

    // Ventana
    winMinimize: () => getCurrentWindow().minimize(),
    winMaximize: () => getCurrentWindow().toggleMaximize(),
    winClose: () => getCurrentWindow().close(),
  };
})();
