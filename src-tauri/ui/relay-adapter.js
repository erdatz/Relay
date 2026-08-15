/* ============================================================
   Relay - relay-adapter.js
   Adaptador real del shell Tauri v2: expone la MISMA API que el
   preload de Electron, pero sobre el puente Tauri
   (window.__TAURI__). Es una implementación del seam "Adapter de
   Relay" (la otra es demo-adapter.js).

   En el navegador, si hay shell Tauri, deja la instancia en
   window.relay (el renderer lo detecta para elegir adapter);
   sin shell no expone nada y corre el modo demo.
   En Node (vitest) exporta la factory con el puente inyectado.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    const T = window.__TAURI__;
    if (!T || !T.core) return; // sin shell Tauri: modo demo
    root.relay = factory().createRelayAdapter(T);
  }
})(typeof self !== "undefined" ? self : this, function () {
  // Suscripción con devolución del unsubscribe (igual contrato que el preload).
  function onEvent(listen, channel, cb) {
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

  /* Factory: recibe el puente Tauri inyectado (tests o shell real). */
  function createRelayAdapter(T) {
    const { invoke } = T.core;
    const { listen } = T.event;
    const { getCurrentWindow } = T.window;

    return {
      mode: "real",

      // Entorno
      envCheck: () => invoke("env_check"),

      // Autenticación
      authStart: (service, options) => invoke("auth_start", { service, options }),
      authLogout: (service, options) => invoke("auth_logout", { service, options }),
      spotifyConfigure: (creds) => invoke("spotify_configure", { creds }),
      onAuthLine: (cb) => onEvent(listen, "auth:line", cb),

      // YouTube: OAuth Desktop oficial (el renderer nunca recibe tokens)
      ytmusicOAuthStart: () => invoke("ytmusic_oauth_start"),
      ytmusicOAuthCancel: () => invoke("ytmusic_oauth_cancel"),

      // YouTube: inicio de sesión con Google en webview propio (método zuno)
      ytmusicLoginStart: () => invoke("ytmusic_login_start"),
      ytmusicLoginCancel: () => invoke("ytmusic_login_cancel"),

      // Compatibilidad avanzada por headers del navegador
      ytmusicSetup: (headersRaw) => invoke("ytmusic_setup", { headersRaw }),

      // Enlaces externos permitidos (solo music.youtube.com)
      openExternal: (url) => invoke("open_external", { url }),

      // Sincronización
      // Contrato shell↔engine (fase 3): el motor emite NDJSON por stdout
      // (progress/summary) y texto humano a stderr; commands.rs parsea los
      // eventos y reemite a la UI el contrato legacy que el renderer conoce
      // (PROGRESS <m> <t> <n> / SUMMARY <json>) — este adapter solo reenvía.
      syncStart: (req) => invoke("sync_start", { req }),
      syncCancel: () => invoke("sync_cancel"),
      onSyncLine: (cb) => onEvent(listen, "sync:line", cb),
      onSyncExit: (cb) => onEvent(listen, "sync:exit", cb),

      // Exportación
      exportOpen: () => invoke("export_open"),
      readNotFound: () => invoke("files_not_found"),

      // Listado real de playlists
      listYtmusic: () => invoke("list_ytmusic"),
      listSpotify: (account) => invoke("list_spotify", { account: account || null }),
      listTidalPlaylists: (account) => invoke("list_tidal_playlists", { account }),

      // Ventana
      winMinimize: () => getCurrentWindow().minimize(),
      winMaximize: () => getCurrentWindow().toggleMaximize(),
      winClose: () => getCurrentWindow().close(),
    };
  }

  return { createRelayAdapter };
});
