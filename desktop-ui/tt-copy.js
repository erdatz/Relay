/* ============================================================
   Relay - tt-copy.js
   Contrato puro del flujo Tidal → Tidal (Slice B, design D7/D8):
   - sentinel de favoritos (misma string que el servicio backend),
   - archivo de sesión por cuenta (REQ-107),
   - args del CLI --tidal-copy-playlist (REQ-001),
   - snippet de auth por cuenta (D7: open_tidal_session(session_file=...)),
   - chequeo per-account del entorno (REQ-107/D8).

   Módulo puro: no toca DOM ni fs. main.js lo usa (CommonJS) y el
   renderer lo carga como script clásico (window.TidalCopy).
   ============================================================ */

"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.TidalCopy = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  // La misma string que usa el servicio backend (FAVORITES_SENTINEL).
  const FAVORITES_SENTINEL = "Favorites / Tracks";

  const SESSION_FILES = {
    source: ".session_source.yml",
    target: ".session_target.yml",
    tidal: ".session.yml",
  };

  /* Cuenta -> archivo de sesión real que usa el CLI (REQ-107/D8):
     sin cuenta (flujos st/yt) -> .session.yml; copy -> source/target. */
  function sessionFileForAccount(account) {
    if (account === "source" || account === "target") return SESSION_FILES[account];
    return SESSION_FILES.tidal;
  }

  /* Snippet -c para auth:start("tidal", {account}) (D7): abre la sesión
     del archivo correcto para cada cuenta. */
  function tidalAuthSnippet(account) {
    return (
      "from spotify_to_tidal.providers.tidal import open_tidal_session; "
      + "open_tidal_session(session_file="
      + JSON.stringify(sessionFileForAccount(account)) + "); "
      + "print('AUTH_OK tidal')"
    );
  }

  /* Args exactos de la copia entre cuentas (REQ-001): el SOURCE puede
     ser el sentinel de favoritos o una playlist nombrada; el nombre de
     destino es opcional (default = nombre de origen en el CLI). */
  function buildTidalCopyArgs({ source, targetName } = {}) {
    const args = ["-m", "spotify_to_tidal", "--tidal-copy-playlist", source];
    if (targetName) args.push("--tidal-copy-target-name", targetName);
    args.push(
      "--tidal-copy-source-file", SESSION_FILES.source,
      "--tidal-copy-target-file", SESSION_FILES.target
    );
    return args;
  }

  /* Args del listado real de playlists de una cuenta (ruta tt): una sola
     sesión, la del archivo de la cuenta pedida (REQ-107/D8). */
  function buildTidalListArgs(account) {
    return [
      "-m", "spotify_to_tidal",
      "--tidal-list-playlists",
      "--tidal-session-file", sessionFileForAccount(account),
    ];
  }

  /* Chequeo per-account del entorno (REQ-107/D8): io inyectado
     ({ exists(name), dirEntries[] }) para verificar sin tocar fs.
     spotifyToken = existe algún .cache-<username> (spotipy); el viejo
     chequeo del directorio .cache estaba muerto (F8) y no cuenta. */
  function checkSessions(io) {
    const has = (name) => Boolean(io && io.exists && io.exists(name));
    const entries = (io && io.dirEntries) || [];
    return {
      tidalSource: has(SESSION_FILES.source),
      tidalTarget: has(SESSION_FILES.target),
      tidalSession: has(SESSION_FILES.tidal),
      spotifyToken: entries.some((n) => n.startsWith(".cache-")),
    };
  }

  return {
    FAVORITES_SENTINEL,
    SESSION_FILES,
    sessionFileForAccount,
    tidalAuthSnippet,
    buildTidalCopyArgs,
    buildTidalListArgs,
    checkSessions,
  };
});
