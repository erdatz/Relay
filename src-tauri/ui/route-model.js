/* ============================================================
   Relay - route-model.js
   Modelo puro de las rutas "Desde → Hacia" (módulo UMD dual):
   el registro ROUTES con los 8 pares entre {spotify, ytmusic,
   tidal} y los helpers de selección del picker. navigation.js
   consume este modelo; los módulos de render derivan su
   taxonomía de aquí (evita comparaciones de strings dispersas).

   No toca DOM ni IPC: tests vitest directos.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.RouteModel = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* ---------- Rutas disponibles (espejo de las capacidades del CLI) ---------- */
  const ROUTES = {
    st: {
      label: "Spotify → Tidal",
      source: "spotify",
      target: "tidal",
      connect: ["spotify", "tidal"],
      connectSub: "Conecta Spotify y Tidal para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Selecciona las playlists de Spotify que quieres copiar a Tidal. Los favoritos cuentan como una playlist.",
      syncSub: "Creando tus playlists en Tidal",
      step2: "Seleccionar",
    },
    yt: {
      label: "YouTube Music → Tidal",
      source: "ytmusic",
      target: "tidal",
      connect: ["ytmusic", "tidal"],
      connectSub: "Conecta YouTube Music y Tidal para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Selecciona las playlists de YouTube Music que quieres copiar a Tidal. Tus Me gusta cuentan como una playlist.",
      syncSub: "Creando tus playlists en Tidal",
      step2: "Seleccionar",
    },
    tt: {
      label: "Tidal → Tidal",
      source: "tidal",
      target: "tidal",
      connect: ["tidalSource", "tidalTarget"],
      connectSub: "Conecta la cuenta origen y la cuenta destino de Tidal para continuar.",
      selectTitle: "Configura la copia",
      selectSub: "Elige qué playlist de la cuenta origen copiar a la cuenta destino. Los favoritos cuentan como una playlist.",
      syncSub: "Copiando entre cuentas Tidal",
      step2: "Configurar",
    },
    ss: {
      label: "Spotify → Spotify",
      source: "spotify",
      target: "spotify",
      connect: ["spotifySource", "spotifyTarget"],
      connectSub: "Conecta la cuenta origen y la cuenta destino de Spotify para continuar.",
      selectTitle: "Configura la copia",
      selectSub: "Elige qué playlist de la cuenta origen copiar a la cuenta destino. Tus Me gusta cuentan como una playlist.",
      syncSub: "Copiando entre cuentas de Spotify",
      step2: "Configurar",
    },
    ts: {
      label: "Tidal → Spotify",
      source: "tidal",
      target: "spotify",
      connect: ["tidal", "spotify"],
      connectSub: "Conecta Tidal y Spotify para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Elige qué playlist de Tidal copiar a tu cuenta de Spotify.",
      syncSub: "Buscando tus canciones en Spotify",
      step2: "Seleccionar",
    },
    ys: {
      label: "YouTube Music → Spotify",
      source: "ytmusic",
      target: "spotify",
      connect: ["ytmusic", "spotify"],
      connectSub: "Conecta YouTube Music y Spotify para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Selecciona las playlists de YouTube Music que quieres copiar a Spotify. Tus Me gusta cuentan como una playlist.",
      syncSub: "Buscando tus canciones en Spotify",
      step2: "Seleccionar",
    },
    ty: {
      label: "Tidal → YouTube Music",
      source: "tidal",
      target: "ytmusic",
      connect: ["tidal", "ytmusic"],
      connectSub: "Conecta Tidal y YouTube Music para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Elige qué playlist de Tidal copiar a tu YouTube Music.",
      syncSub: "Buscando tus canciones en YouTube Music",
      step2: "Seleccionar",
    },
    sy: {
      label: "Spotify → YouTube Music",
      source: "spotify",
      target: "ytmusic",
      connect: ["spotify", "ytmusic"],
      connectSub: "Conecta Spotify y YouTube Music para continuar.",
      selectTitle: "Elige qué mover",
      selectSub: "Selecciona las playlists de Spotify que quieres copiar a YouTube Music.",
      syncSub: "Buscando tus canciones en YouTube Music",
      step2: "Seleccionar",
    },
  };

  /* Nombres legibles de los servicios. */
  const SERVICE_LABELS = { spotify: "Spotify", ytmusic: "YouTube Music", tidal: "Tidal" };

  /* Par origen+destino → id de ruta (null si el par no existe). */
  function routeFor(source, target) {
    return Object.keys(ROUTES).find((id) => {
      const r = ROUTES[id];
      return r.source === source && r.target === target;
    }) || null;
  }

  /* ¿Puede el usuario elegir este par? (YouTube → YouTube no existe). */
  function isValidPair(source, target) {
    if (source === "ytmusic" && target === "ytmusic") return false;
    return routeFor(source, target) !== null;
  }

  /* Taxonomía de las rutas para los renderers:
     - accountSource: selectores de cuenta origen/destino (tt/ss) o de la
       cuenta única (ts/ty);
     - nameDestination: destino SIEMPRE por nombre (ts/ys/ty/sy);
     - multiSource: lista de playlists seleccionable (yt/ys/sy);
     - twoAccounts: dos cuentas del mismo servicio (tt/ss);
     - ytDestination: YouTube como destino (exige conexión manual). */
  function routeKind(route) {
    const meta = ROUTES[route];
    if (!meta) return {};
    return {
      accountSource: route === "tt" || route === "ss" || route === "ts" || route === "ty",
      nameDestination: route === "ts" || route === "ys" || route === "ty" || route === "sy",
      multiSource: route === "yt" || route === "ys" || route === "sy",
      twoAccounts: route === "tt" || route === "ss",
      ytDestination: meta.target === "ytmusic",
    };
  }

  /* Sentinel de favoritos del ORIGEN según el servicio de la cuenta
     (Tidal: "Favorites / Tracks"; Spotify: "Liked Songs"; YT: "LM"). */
  const SOURCE_SENTINELS = {
    tidal: "Favorites / Tracks",
    spotify: "Liked Songs",
    ytmusic: "LM",
  };

  function sourceSentinel(route) {
    const meta = ROUTES[route];
    return meta ? SOURCE_SENTINELS[meta.source] : SOURCE_SENTINELS.tidal;
  }

  return {
    ROUTES,
    SERVICE_LABELS,
    SOURCE_SENTINELS,
    routeFor,
    isValidPair,
    routeKind,
    sourceSentinel,
  };
});
