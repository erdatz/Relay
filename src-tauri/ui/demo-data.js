/* ============================================================
   Relay - demo-data.js
   Datos de ejemplo del modo demo (módulo puro, UMD dual).
   Antes vivían en app.js; el DemoAdapter y el render demo los
   consumen desde aquí.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.DemoData = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const PLAYLISTS_SPOTIFY = [
    { id: "fav",      name: "Favoritos",        count: 128, liked: true },
    { id: "chill",    name: "Chill Focus",      count: 84 },
    { id: "gym",      name: "Gym Rotation",     count: 57 },
    { id: "road",     name: "Road Trip 2024",   count: 112 },
    { id: "discover", name: "Discover Weekly",  count: 30 },
    { id: "latin",    name: "Latin Hits",       count: 46 },
    { id: "sunday",   name: "Sunday Morning",   count: 23 },
    { id: "coding",   name: "Coding Beats",     count: 61 },
    { id: "karaoke",  name: "Karaoke Night",    count: 39 },
  ];

  const PLAYLISTS_YT = [
    { id: "yt-liked",    name: "Me gusta",              count: 213, liked: true },
    { id: "yt-mix1",     name: "Mix de descubrimiento", count: 50 },
    { id: "yt-mix2",     name: "Mix para el gym",       count: 61 },
    { id: "yt-road",     name: "Road Trip 2025",        count: 88 },
    { id: "yt-lofi",     name: "Lo-fi para estudiar",   count: 45 },
    { id: "yt-rock",     name: "Clásicos del rock",     count: 74 },
    { id: "yt-reggaeton",name: "Reggaetón 2025",        count: 39 },
  ];

  const TIDAL_FAVORITES = 342; // pistas de ejemplo (demo)

  const MISSING_SONGS = [
    { song: "Bzrp Music Sessions, Vol. 53", artist: "Bizarrap y Quevedo" },
    { song: "La Bachata (remix)",           artist: "Manuel Turizo" },
    { song: "TQG",                          artist: "Karol G y Shakira" },
    { song: "Monaco",                       artist: "Bad Bunny" },
  ];

  /* Lista demo de la ruta (st/yt). */
  function playlistsFor(route) {
    return route === "yt" ? PLAYLISTS_YT : PLAYLISTS_SPOTIFY;
  }

  return {
    PLAYLISTS_SPOTIFY,
    PLAYLISTS_YT,
    TIDAL_FAVORITES,
    MISSING_SONGS,
    playlistsFor,
  };
});
