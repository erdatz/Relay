/* ============================================================
   Relay - sync-request.js
   Lógica pura del request de sincronización (módulo UMD dual):
   - validación de URI de playlist de Spotify,
   - construcción del payload de sync_start por ruta y modo
     (st: all/favorites/uri/playlists/reimport; yt: sync/analyze;
     tt: favoritos/playlist existente/nueva/favorites-export).

   No toca DOM ni IPC: los valores de inputs se pasan por
   parámetros. El contrato lo consume relay-adapter (syncStart).
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.SyncRequest = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* URI de playlist de Spotify aceptable: spotify:playlist:<id>,
     enlace open.spotify.com/playlist/<id>, o el ID pelado (22 chars). */
  function isValidSpotifyUri(uri) {
    return /^(spotify:playlist:[A-Za-z0-9]+|https?:\/\/open\.spotify\.com\/playlist\/[A-Za-z0-9]+|[A-Za-z0-9]{22})$/.test(uri);
  }

  /* Payload de options para sync_start según ruta y modo. Espejo
     exacto del armado que hacía app.js: el modo reimport tiene
     prioridad en st; yt agrega targetName solo si hay nombre; tt
     distingue favorites-export (single-account) de la copia con
     origen + destino; ss copia entre cuentas de Spotify (destino
     existente por id o nuevo por nombre); ts/ys/ty/sy sincronizan
     hacia un destino resuelto por nombre. */
  function buildSyncOptions({
    route,
    reimportName,
    stMode,
    stUri,
    selected,
    ytMode,
    ytTargetName,
    shareFavorites,
    shareFavoritesName,
    ttSource,
    ttTargetMode,
    ttTargetName,
    playlistName,
    favoritesSentinel,
  }) {
    if (route === "st") {
      return reimportName
        ? { mode: "reimport", playlistName: reimportName }
        : stMode === "uri"
          ? { mode: "uri", uri: stUri.trim() }
          : stMode === "playlists"
            ? { mode: "playlists", playlistIds: [...selected] }
            : { mode: stMode };
    }

    if (route === "yt") {
      // analyze = preview (no crea playlist); targetName opcional.
      const targetName = (ytTargetName || "").trim();
      return {
        mode: ytMode,
        playlists: [...selected],
        ...(targetName ? { targetName } : {}),
      };
    }

    if (shareFavorites) {
      // F2b: export single-account — favoritos → playlist compartible.
      return {
        mode: "favorites-export",
        playlistName: (shareFavoritesName || "").trim() || "Mis favoritos",
      };
    }

    if (route === "ss") {
      // Spotify → Spotify: origen (Me gusta o playlist) + destino
      // existente (targetId) o nuevo por nombre (targetName).
      const payload = {
        source: ttSource || favoritesSentinel,
      };
      if (ttTargetMode === "existing") {
        payload.targetId = ttTargetName || "";
      } else {
        payload.targetName = (playlistName || "").trim() || "Mis favoritos";
      }
      return payload;
    }

    // ts / ty: origen único (select de cuenta) + playlist destino por nombre.
    if (route === "ts" || route === "ty") {
      return {
        source: ttSource || favoritesSentinel,
        targetName: (playlistName || "").trim() || "Mis favoritos",
      };
    }

    // ys / sy: multi-select de playlists + playlist destino por nombre
    // (el shell arma un job por playlist).
    if (route === "ys" || route === "sy") {
      return {
        mode: "sync",
        playlists: [...selected],
        targetName: (playlistName || "").trim() || "Mis favoritos",
      };
    }

    // tt (D7): playlist de la cuenta origen + destino elegido.
    // Favoritos como destino exige el sentinel (el servicio lo interpreta);
    // playlist existente lleva su nombre exacto; "nueva" el nombre escrito.
    let targetName;
    if (ttTargetMode === "favorites") {
      targetName = favoritesSentinel;
    } else if (ttTargetMode === "existing") {
      targetName = ttTargetName;
    } else {
      targetName = playlistName;
    }
    return {
      source: ttSource || favoritesSentinel,
      targetName,
    };
  }

  return { isValidSpotifyUri, buildSyncOptions };
});
