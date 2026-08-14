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

  /* Playlists demo de una cuenta de Tidal (favoritos primero), con la
     misma forma que emite el CLI (isFavorites / name / count). */
  const PLAYLISTS_TIDAL = [
    { id: "t-fav",      name: "Mis favoritos", count: 342, isFavorites: true },
    { id: "t-chill",    name: "Chill Vibes",   count: 64 },
    { id: "t-workout",  name: "Workout Mix",   count: 51 },
    { id: "t-90s",      name: "90s Classics",  count: 96 },
  ];

  const MISSING_SONGS = [
    { song: "Bzrp Music Sessions, Vol. 53", artist: "Bizarrap y Quevedo" },
    { song: "La Bachata (remix)",           artist: "Manuel Turizo" },
    { song: "TQG",                          artist: "Karol G y Shakira" },
    { song: "Monaco",                       artist: "Bad Bunny" },
  ];

  /* Lista demo de la ruta, según el servicio ORIGEN. */
  function playlistsFor(route) {
    if (route === "yt" || route === "ys") return PLAYLISTS_YT;
    if (route === "tt" || route === "ts" || route === "ty") return PLAYLISTS_TIDAL;
    return PLAYLISTS_SPOTIFY;
  }

  return {
    PLAYLISTS_SPOTIFY,
    PLAYLISTS_YT,
    PLAYLISTS_TIDAL,
    TIDAL_FAVORITES,
    MISSING_SONGS,
    playlistsFor,
  };
});
