/* ============================================================
   Relay - preload
   Expone una API mínima y segura al renderer via contextBridge.
   El renderer detecta Electron con window.relay; sin él, corre
   el modo demo del prototipo web.
   ============================================================ */

"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("relay", {
  // Entorno
  envCheck: () => ipcRenderer.invoke("env:check"),

  // Autenticación
  authStart: (service, options) => ipcRenderer.invoke("auth:start", service, options),
  authLogout: (service, options) => ipcRenderer.invoke("auth:logout", service, options),
  onAuthLine: (cb) => {
    const h = (_e, line) => cb(line);
    ipcRenderer.on("auth:line", h);
    return () => ipcRenderer.removeListener("auth:line", h);
  },

  // Sincronización
  syncStart: (req) => ipcRenderer.invoke("sync:start", req),
  syncCancel: () => ipcRenderer.invoke("sync:cancel"),
  onSyncLine: (cb) => {
    const h = (_e, line) => cb(line);
    ipcRenderer.on("sync:line", h);
    return () => ipcRenderer.removeListener("sync:line", h);
  },
  onSyncExit: (cb) => {
    const h = (_e, result) => cb(result);
    ipcRenderer.on("sync:exit", h);
    return () => ipcRenderer.removeListener("sync:exit", h);
  },

  // Exportación
  exportOpen: () => ipcRenderer.invoke("export:open"),
  readNotFound: () => ipcRenderer.invoke("files:notFound"),

  // Listado real de playlists de YouTube Music
  listYtmusic: () => ipcRenderer.invoke("list:ytmusic"),

  // Listado real de playlists de Spotify (ruta st, F1b)
  listSpotify: () => ipcRenderer.invoke("list:spotify"),

  // Listado real de playlists de una cuenta Tidal (ruta tt)
  listTidalPlaylists: (account) => ipcRenderer.invoke("list:tidal-playlists", account),

  // Ventana
  winMinimize: () => ipcRenderer.send("win:minimize"),
  winMaximize: () => ipcRenderer.send("win:maximize"),
  winClose: () => ipcRenderer.send("win:close"),
});
