/* ============================================================
   Relay - selection.js
   Lógica pura de la selección (módulo UMD dual: script clásico
   en el navegador, CommonJS en Node para vitest).

   Cómputo del alcance de la selección por ruta/modo, totales y
   etiquetas. No toca DOM ni IPC: recibe el estado y los datos
   (demo o reales) por parámetros.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.Selection = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* Lista demo que corresponde a la ruta (st/yt; tt no tiene lista
     de selección y cae en la de Spotify como antes). La forma es la
     del export de demo-data.js (PLAYLISTS_SPOTIFY/PLAYLISTS_YT). */
  function playlistDataFor(route, demoData) {
    return route === "yt" ? demoData.PLAYLISTS_YT : demoData.PLAYLISTS_SPOTIFY;
  }

  /* Playlists seleccionadas de la lista de la ruta. */
  function selectedPlaylists({ route, selected, demoData }) {
    return playlistDataFor(route, demoData).filter((p) => selected.has(p.id));
  }

  /* Total de pistas del flujo: ruta tt = favoritos de la cuenta
     origen; st/yt = suma de los counts seleccionados. */
  function routeTotal({ route, selected, demoData, demoFavorites }) {
    if (route === "tt") return demoFavorites;
    return selectedPlaylists({ route, selected, demoData }).reduce(
      (sum, p) => sum + p.count,
      0
    );
  }

  /* Alcance de la selección tal como lo ve el usuario:
     { playlists, songs } — playlists null significa "toda la
     biblioteca" (modo Todo real de la ruta st). En modo real las
     canciones se conocen solo cuando hay listas cargadas (tt) o
     durante la sincronización (st/yt), por eso devuelve 0. */
  function selectionScope({
    route,
    real,
    stMode,
    selected,
    ttSource,
    ttSourcePlaylists,
    favoritesSentinel,
    demoData,
    demoFavorites,
  }) {
    if (route === "tt") {
      if (real && ttSourcePlaylists) {
        // Listas reales cargadas: el conteo del ítem origen se conoce.
        const sourceName = ttSource || favoritesSentinel;
        const item = ttSourcePlaylists.find((p) =>
          p.isFavorites ? sourceName === favoritesSentinel : p.name === sourceName
        );
        return { playlists: 1, songs: item ? item.count : 0 };
      }
      return { playlists: 1, songs: real ? 0 : demoFavorites };
    }
    if (real && route === "st") {
      if (stMode === "all") return { playlists: null, songs: 0 }; // "Todo": la biblioteca entera
      if (stMode === "favorites") return { playlists: 1, songs: 0 };
      if (stMode === "uri") return { playlists: 1, songs: 0 };
      if (stMode === "playlists") return { playlists: selected.size, songs: 0 };
    }
    if (real && route === "yt") {
      return { playlists: selected.size, songs: 0 };
    }
    const playlists = selectedPlaylists({ route, selected, demoData });
    return {
      playlists: playlists.length,
      songs: playlists.reduce((sum, p) => sum + p.count, 0),
    };
  }

  /* Etiqueta del alcance para el resumen ("Toda tu biblioteca" o
     "N playlist(s)"). */
  function scopeLabel(summary) {
    if (summary.playlists === null) return "Toda tu biblioteca";
    return `${summary.playlists} ${summary.playlists === 1 ? "playlist" : "playlists"}`;
  }

  /* Etiqueta legible del destino elegido (tt): favoritos, playlist
     existente o el nombre nuevo escrito por el usuario. */
  function ttTargetLabel({ real, ttTargetMode, ttTargetName, playlistName }) {
    if (real && ttTargetMode === "existing") {
      return ttTargetName || "Mis favoritos";
    }
    if (real && ttTargetMode === "new") {
      return playlistName || "Mis favoritos";
    }
    if (real) return "Mis favoritos";
    return playlistName || "Mis favoritos";
  }

  return { playlistDataFor, selectedPlaylists, routeTotal, selectionScope, scopeLabel, ttTargetLabel };
});
