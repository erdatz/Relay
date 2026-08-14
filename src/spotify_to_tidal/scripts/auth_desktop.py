"""Desktop-shell OAuth launcher (Tauri/Electron UI backend).

The desktop shell used to spawn ``python -c`` snippets to open a session
(SpoTify or Tidal). A PyInstaller-bundled engine is a plain executable and
cannot accept ``-c``, so this script replaces those snippets with explicit
subcommands that keep the exact output contract the shell relies on:

* success: the first stdout line is exactly ``AUTH_OK <service>``; exit 0.
* failure: a clear message on stderr; exit code 1.

Run with ``python -m spotify_to_tidal.scripts.auth_desktop <service>`` after
installing the package. Never prompts (no ``input()``/``getpass()``).
"""

from __future__ import annotations

import argparse
import sys
from typing import NoReturn

from ..config.loader import load_config
from ..providers.spotify import open_spotify_session
from ..providers.tidal import open_tidal_session

__all__ = ["main"]

AUTH_OK_PREFIX = "AUTH_OK"

# Valores de ejemplo de config.yml: son truthy pero inútiles, y mandar a
# spotipy con ellos cuelga el flujo esperando un callback que nunca llega.
PLACEHOLDER_CREDENTIALS = {
    "your_client_id",
    "your_client_secret",
    "your_spotify_username",
}


def _fail(message: str) -> NoReturn:
    print(message, file=sys.stderr)
    sys.exit(1)


def auth_spotify(cache_file: str | None = None) -> None:
    """Open a Spotify session via spotipy and print the AUTH_OK contract.

    ``cache_file`` overrides the default ``.cache-<username>`` path —
    the per-account sessions (source/target of Spotify → Spotify) use it.
    """
    try:
        config = load_config()
    except ValueError as e:
        # Config rota: fail-fast con mensaje claro (no traceback).
        _fail(f"ERROR: {e}")
    spotify = config.spotify
    if not spotify.get("client_id") or not spotify.get("client_secret"):
        _fail(
            "config.yml no tiene client_id/client_secret de Spotify. "
            "Configuralos para conectar la cuenta."
        )
    if any(
        str(spotify.get(key) or "").strip() in PLACEHOLDER_CREDENTIALS
        for key in ("client_id", "client_secret", "username")
    ):
        _fail(
            "config.yml usa los valores de ejemplo (your_client_id / "
            "your_client_secret). Completá la configuración de Spotify "
            "desde la aplicación (botón «Conectar») y registra el redirect "
            "URI http://127.0.0.1:8888/callback en developer.spotify.com "
            "para conectar."
        )
    open_spotify_session(spotify, cache_file=cache_file)  # abre navegador y persiste cache
    print(f"{AUTH_OK_PREFIX} spotify")


def auth_tidal(session_file: str | None) -> None:
    """Open (or restore) a Tidal session for the given account session file."""
    open_tidal_session(session_file=session_file or ".session.yml")
    print(f"{AUTH_OK_PREFIX} tidal")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="auth_desktop",
        description="Abre una sesión OAuth para el shell de escritorio.",
    )
    parser.add_argument(
        "service",
        choices=["spotify", "tidal"],
        help="Servicio cuya sesión hay que abrir/restaurar.",
    )
    parser.add_argument(
        "--session-file",
        default=None,
        help="Archivo de sesión Tidal (.session.yml por defecto; "
        ".session_source.yml / .session_target.yml para la copia tt).",
    )
    parser.add_argument(
        "--cache-file",
        default=None,
        help="Archivo de cache de token de Spotify (por defecto .cache-<username>; "
        ".cache-spotify-source / .cache-spotify-target para la copia ss).",
    )
    args = parser.parse_args(argv)

    try:
        if args.service == "spotify":
            auth_spotify(args.cache_file)
        else:
            auth_tidal(args.session_file)
    except KeyboardInterrupt:
        _fail("Autorización cancelada.")
    except Exception as exc:  # noqa: BLE001 — el shell muestra el mensaje
        _fail(f"No se pudo conectar: {exc}")


if __name__ == "__main__":
    main()
