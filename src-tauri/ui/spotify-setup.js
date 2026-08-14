"use strict";

/* ============================================================
   Relay - spotify-setup.js
   Lógica pura del modal de configuración de Spotify: decidir
   cuándo hace falta (gating) y validar las credenciales antes de
   enviarlas al backend. El wiring del DOM vive en modals.js
   (mismo patrón que yt-setup.js).

   Reglas de validación espejadas con el backend (spotify_config.rs):
   no vacíos, no placeholders de ejemplo, sin caracteres que rompan
   el YAML. El backend es la autoridad final; acá solo se evita el
   round-trip con errores obvios.
   ============================================================ */

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.SpotifySetup = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  const PLACEHOLDERS = new Set([
    "your_client_id",
    "your_client_secret",
    "your_spotify_username",
  ]);

  // Caracteres que romperían un valor YAML sin comillas.
  const UNSAFE = /[\n:#]/;

  /* ¿Falta configurar Spotify? Solo en modo real (envState existe) y
     cuando el backend reporta credenciales vacías o de ejemplo. */
  function needsSpotifySetup(envState) {
    return !!envState && !envState.spotifyOk;
  }

  /* Devuelve null si las credenciales son válidas, o el mensaje de
     error del primer campo inválido (mismos labels que el backend). */
  function validateSpotifyCredentials(creds) {
    const fields = [
      ["client_id", creds.clientId],
      ["client_secret", creds.clientSecret],
      ["username", creds.username],
    ];
    for (const [field, raw] of fields) {
      const value = String(raw || "").trim();
      if (!value) return `El campo ${field} está vacío.`;
      if (PLACEHOLDERS.has(value)) {
        return `El campo ${field} usa el valor de ejemplo. Pegá las credenciales reales de tu app de Spotify.`;
      }
      if (UNSAFE.test(value)) {
        return `El campo ${field} tiene caracteres no válidos.`;
      }
    }
    return null;
  }

  return { needsSpotifySetup, validateSpotifyCredentials };
});
