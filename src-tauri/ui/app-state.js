/* ============================================================
   Relay - app-state.js
   Estado de la app.

   El estado es un objeto único compartido por los módulos de
   render (script clásico: la const es visible entre scripts).
   El ciclo de vida de los one-shots (reimport, analyze,
   share-favorites) vive en one-shots.js (módulo puro con
   tests): captureSyncOneShots(state) los consume y los
   resetea en un solo lugar.
   ============================================================ */

"use strict";

const state = {
  step: 1,
  route: "st",
  connected: {
    spotify: false,
    ytmusic: false,
    tidal: false,
    tidalSource: false,
    tidalTarget: false,
    spotifySource: false,
    spotifyTarget: false,
  },
  ytmusicMode: null, // "official" | "legacy" | null (conexión de YouTube)
  selected: new Set(),
  stMode: "all",
  ytMode: "sync", // F2a: "sync" | "analyze" (preview sin tocar Tidal)
  shareFavorites: false, // F2b: export single-account activo
  lastJobKind: "sync", // F2b: "sync" | "favorites-export" para la pantalla 4
  ytTargetName: "", // F2c: nombre opcional de la playlist destino en Tidal
  reimportName: null, // F1a: playlist destino del reimport (null = sync normal)
  stUri: "",
  playlistName: "Mis favoritos",
  ttSource: TT_SOURCE_FAVORITES, // playlist de la cuenta origen (D7)
  ttTargetMode: "favorites", // destino tt: "favorites" | "existing" | "new"
  ttTargetName: "", // nombre de la playlist existente elegida como destino
  ttSourcePlaylists: null, // listas reales cargadas: origen y destino
  ttTargetPlaylists: null,
  ttListsLoading: false,
  ttListsError: false,
  syncTimer: null,
  syncDone: false,
  syncStarting: false,
  reviewOpen: false,
  syncElapsed: 0,
  played: false, // si la demo de sync ya se ejecutó
  cancelRequested: false, // true cuando el usuario pidió cancelar (D6)
  lastExit: null, // último payload de sync:exit (resumen + elapsed, T-13)
  lastStatus: null, // estado resuelto de la última sync (pantalla 4)
  realStats: SummaryParser.createStats(), // stats parseadas del CLI real (D4)
};
