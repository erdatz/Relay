/* ============================================================
   Relay - dom.js
   Referencias y hechos del entorno compartidos por los módulos:
   - $ (getElementById),
   - REDUCED (prefers-reduced-motion),
   - TT_SOURCE_FAVORITES (sentinel de favoritos tt),
   - capturas de nodos (screens, stepNavs, pickerOptions, accountStrip),
   - sincronización del value de los <option> de favoritos tt.

   Debe cargarse después de tt-copy.js (usa su sentinel).
   ============================================================ */

"use strict";

const $ = (id) => document.getElementById(id);

const REDUCED = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/* Sentinel de favoritos del CLI de copia (misma string que tt-copy.js:
   el módulo define la verdad; esto es solo un respaldo por si carga
   fuera de orden). */
const TT_SOURCE_FAVORITES =
  (window.TidalCopy && window.TidalCopy.FAVORITES_SENTINEL) || "Favorites / Tracks";

// El <option> de los selects tt no puede ejecutar JS: sincronizamos su
// value con la fuente de verdad de tt-copy.js (LOW: drift silencioso).
const ttFavoritesOption = $("ttFavoritesOption");
if (ttFavoritesOption) ttFavoritesOption.value = TT_SOURCE_FAVORITES;
const ttTargetFavoritesOption = $("ttTargetFavoritesOption");
if (ttTargetFavoritesOption) ttTargetFavoritesOption.value = TT_SOURCE_FAVORITES;

const screens = {
  1: document.querySelector('[data-step="1"]'),
  2: document.querySelector('[data-step="2"]'),
  3: document.querySelector('[data-step="3"]'),
  4: document.querySelector('[data-step="4"]'),
};

const stepNavs = document.querySelectorAll("[data-stepnav]");
/* Picker Desde → Hacia: cada botón tiene data-picker-option="source|target"
   y data-service="spotify|ytmusic|tidal". Array (no NodeList) para poder
   usar .find() en navigation.js. */
const pickerOptions = Array.from(document.querySelectorAll(".service-option"));
const accountStrip = $("accountStrip");
