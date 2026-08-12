/* ============================================================
   Relay - yt-setup.js
   Lógica pura de la conexión manual de YouTube Music (UMD dual):
   - extracción de la cookie del texto pegado (bloque de headers
     o cookie pelada),
   - validación temprana de sesión autenticada (__Secure-3PAPISID),
   - armado del bloque de headers que espera el backend.

   No toca DOM ni IPC: entra texto, salen valores.
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.YtSetup = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  /* Si el texto trae líneas "cookie: valor" (bloque completo de
     Request Headers), toma el valor; si no, usa el texto tal cual
     (el usuario pegó solo la cookie). */
  function extractCookieValue(raw) {
    const lines = String(raw || "").split(/\r?\n/);
    const line = lines.map((l) => l.trim()).find((l) => /^cookie:/i.test(l));
    if (line) return line.replace(/^cookie:\s*/i, "").trim();
    return String(raw || "").trim();
  }

  /* ytmusicapi exige __Secure-3PAPISID para recalcular el
     SAPISIDHASH; sin él la sesión falla en el backend. */
  function isYtAuthCookie(value) {
    return value.includes("__Secure-3PAPISID");
  }

  /* Bloque de headers para ytmusic_setup: X-Goog-AuthUser fijo en 0
     (cuenta única) y authorization con el marcador SAPISIDHASH
     (ytmusicapi lo recalcula real en cada request). */
  function buildYtCookieBlock(cookieValue) {
    return `Cookie: ${cookieValue}\nX-Goog-AuthUser: 0\nauthorization: SAPISIDHASH 0_dummy`;
  }

  return { extractCookieValue, isYtAuthCookie, buildYtCookieBlock };
});
