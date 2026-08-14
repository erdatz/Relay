"""argparse setup + dispatcher.

The dispatcher is a flat ``if`` chain (no nested logic, no global
state) — each branch builds a small ``CliContext`` and hands off to a
command module.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass

from ..config import DEFAULT_CONFIG_PATH, AppConfig, load_config


@dataclass
class CliContext:
    """Everything a command needs to do its job, built in :func:`main`."""

    args: argparse.Namespace
    config: AppConfig
    ytmusic_headers: str
    ytmusic_user: str | None
    ytmusic_client_id: str | None
    ytmusic_client_secret: str | None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spotify_to_tidal")
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help="location of the config file",
    )
    parser.add_argument(
        "--uri",
        help="synchronize a specific URI instead of the one in the config",
    )
    parser.add_argument(
        "--sync-favorites",
        action=argparse.BooleanOptionalAction,
        help="synchronize the favorites",
    )
    parser.add_argument(
        "--spotify-list",
        action="store_true",
        help="list the current user's Spotify playlists (one per line) and exit",
    )
    parser.add_argument(
        "--spotify-cache-file",
        metavar="PATH",
        default=None,
        help="Spotify token cache file to open the session from (per-account "
        "sessions use this; default: .cache-<username> from config)",
    )
    parser.add_argument(
        "--include-liked",
        action="store_true",
        help="with --spotify-list, also emit the Liked Songs pseudo-playlist "
        "as a favorites event first",
    )
    parser.add_argument(
        "--spotify-playlists",
        nargs="+",
        metavar="PLAYLIST_ID",
        help=(
            "synchronize specific Spotify playlists by id (each maps to the "
            "Tidal playlist of the same name; created when missing)"
        ),
    )
    parser.add_argument(
        "--tidal-favorites-to-playlist",
        metavar="PLAYLIST_NAME",
        help=(
            "copy all your Tidal liked songs into a shareable playlist "
            "(creates or updates it)"
        ),
    )
    parser.add_argument(
        "--tidal-copy-playlist",
        metavar="SOURCE",
        help=(
            "copy favorites (or a named playlist) between two Tidal accounts "
            "using --tidal-copy-source-file/--tidal-copy-target-file"
        ),
    )
    parser.add_argument(
        "--tidal-copy-target-name",
        metavar="NAME",
        help="destination playlist name for the copy (default = source name)",
    )
    parser.add_argument(
        "--tidal-copy-source-file",
        metavar="PATH",
        default=".session_source.yml",
        help="source account Tidal session file (default: .session_source.yml)",
    )
    parser.add_argument(
        "--tidal-copy-target-file",
        metavar="PATH",
        default=".session_target.yml",
        help="target account Tidal session file (default: .session_target.yml)",
    )
    parser.add_argument(
        "--tidal-list-playlists",
        action="store_true",
        help="list the playlists of a Tidal account (favorites first) and exit",
    )
    parser.add_argument(
        "--tidal-session-file",
        dest="tidal_list_session_file",
        metavar="PATH",
        default=".session.yml",
        help="Tidal session file to list playlists from (default: .session.yml)",
    )

    # Spotify → Spotify (two accounts)
    parser.add_argument(
        "--spotify-copy-playlist",
        metavar="SOURCE",
        help=(
            "copy Liked Songs (or a playlist by id) between two Spotify "
            "accounts using --spotify-copy-source-file/--spotify-copy-target-file"
        ),
    )
    parser.add_argument(
        "--spotify-copy-source-file",
        metavar="PATH",
        default=".cache-spotify-source",
        help="source account Spotify token cache file (default: .cache-spotify-source)",
    )
    parser.add_argument(
        "--spotify-copy-target-file",
        metavar="PATH",
        default=".cache-spotify-target",
        help="target account Spotify token cache file (default: .cache-spotify-target)",
    )
    parser.add_argument(
        "--spotify-copy-target-name",
        metavar="NAME",
        help="destination playlist name (reused if it exists, created otherwise)",
    )
    parser.add_argument(
        "--spotify-copy-target-existing",
        metavar="PLAYLIST_ID",
        help="add to an existing destination playlist by id instead of by name",
    )

    # Tidal / YT Music → Spotify
    parser.add_argument(
        "--to-spotify-source",
        metavar="SOURCE",
        choices=["tidal", "ytmusic"],
        help="source service of a Tidal → Spotify or YT Music → Spotify sync",
    )
    parser.add_argument(
        "--to-spotify-playlist",
        metavar="PLAYLIST_ID_OR_NAME",
        help="source playlist (Tidal name or YT Music id) for the to-Spotify sync",
    )
    parser.add_argument(
        "--to-spotify-liked",
        action="store_true",
        help="sync the source's liked songs instead of a named playlist",
    )
    parser.add_argument(
        "--to-spotify-target-name",
        metavar="NAME",
        help="destination Spotify playlist name (reused if it exists, created otherwise)",
    )

    # Tidal / Spotify → YT Music
    parser.add_argument(
        "--to-ytmusic-source",
        metavar="SOURCE",
        choices=["tidal", "spotify"],
        help="source service of a Tidal → YT Music or Spotify → YT Music sync",
    )
    parser.add_argument(
        "--to-ytmusic-playlist",
        metavar="PLAYLIST_ID_OR_NAME",
        help="source playlist (Tidal name or Spotify id) for the to-YT Music sync",
    )
    parser.add_argument(
        "--to-ytmusic-liked",
        action="store_true",
        help="sync the source's liked songs instead of a named playlist",
    )
    parser.add_argument(
        "--to-ytmusic-target-name",
        metavar="NAME",
        help="destination YT Music playlist name (reused if it exists, created otherwise)",
    )

    # YouTube Music flags
    parser.add_argument(
        "--ytmusic-headers",
        metavar="PATH",
        default=".ytmusic_headers.json",
        help="path to the YouTube Music headers JSON",
    )
    parser.add_argument(
        "--ytmusic-setup",
        action="store_true",
        help="run `ytmusicapi.setup()` to create the headers JSON, then exit",
    )
    parser.add_argument(
        "--ytmusic-oauth",
        action="store_true",
        help="run OAuth setup helper to create the oauth.json file and exit",
    )
    parser.add_argument(
        "--ytmusic-list",
        action="store_true",
        help="list YouTube Music playlists (liked songs at the top) and exit",
    )
    parser.add_argument(
        "--ytmusic-analyze",
        metavar="PLAYLIST_ID_OR_URL",
        help="analyze a YT Music playlist + write CSV/TXT (no playlist created)",
    )
    parser.add_argument(
        "--ytmusic-sync",
        metavar="PLAYLIST_ID_OR_URL",
        help="full sync: analyze + create the Tidal playlist + add tracks",
    )
    parser.add_argument(
        "--ytmusic-liked",
        action="store_true",
        help="shorthand for --ytmusic-sync LM (your YT Music liked songs)",
    )
    parser.add_argument(
        "--ytmusic-target-name",
        metavar="NAME",
        help="custom destination Tidal playlist name (default = source name)",
    )
    parser.add_argument(
        "--ytmusic-output-dir",
        metavar="DIR",
        default=".",
        help="directory to write CSV/TXT exports (default: current dir)",
    )
    parser.add_argument(
        "--ytmusic-dry",
        action="store_true",
        help="dry-run: analyze + print stats but don't write exports or create a playlist",
    )
    parser.add_argument(
        "--ytmusic-user",
        metavar="USER_ID",
        help="YouTube Music brand account user ID (optional)",
    )
    return parser


def _reconfigure_streams() -> None:
    """Force UTF-8 stdout/stderr (Windows defaults to cp1252)."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]


def _build_context(args: argparse.Namespace) -> CliContext:
    config = load_config(args.config)
    ytmusic_headers = args.ytmusic_headers
    if ytmusic_headers == ".ytmusic_headers.json":
        ytmusic_headers = config.ytmusic_headers_file(default=ytmusic_headers)
    return CliContext(
        args=args,
        config=config,
        ytmusic_headers=ytmusic_headers,
        ytmusic_user=args.ytmusic_user or config.ytmusic_user(),
        ytmusic_client_id=config.ytmusic_client_id(),
        ytmusic_client_secret=config.ytmusic_client_secret(),
    )


def main() -> None:
    _reconfigure_streams()
    parser = _build_parser()
    args = parser.parse_args()

    try:
        ctx = _build_context(args)
    except ValueError as e:
        # Config rota (YAML inválido / no-mapping): fail-fast con mensaje
        # claro en vez de seguir con una config vacía silenciosa.
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    # --- YouTube Music setup commands (no Spotify needed) -------------------
    if args.ytmusic_oauth:
        from .commands.ytmusic_setup import run_oauth

        run_oauth(ctx)
        return

    if args.ytmusic_setup:
        from .commands.ytmusic_setup import run_browser_setup

        run_browser_setup(ctx)
        return

    if args.ytmusic_list:
        from .commands.ytmusic_list import run_list

        run_list(ctx)
        return

    if args.ytmusic_analyze or args.ytmusic_sync or args.ytmusic_liked:
        from .commands.ytmusic_sync import run_analyze_or_sync

        run_analyze_or_sync(ctx)
        return

    # --- Tidal: list playlists (Tidal → Tidal route source picker) -----------
    if args.tidal_list_playlists:
        from .commands.tidal_list import run_list

        run_list(ctx)
        return

    # --- Tidal-only command -------------------------------------------------
    if args.tidal_favorites_to_playlist:
        from .commands.tidal_favorites import run_export_favorites

        run_export_favorites(ctx)
        return

    # --- Tidal → Tidal two-account copy -------------------------------------
    if args.tidal_copy_playlist:
        from .commands.tidal_copy import run_tidal_copy

        run_tidal_copy(ctx)
        return

    # --- Spotify → Spotify two-account copy ---------------------------------
    if args.spotify_copy_playlist:
        from .commands.spotify_copy import run_spotify_copy

        run_spotify_copy(ctx)
        return

    # --- Tidal / YT Music → Spotify -----------------------------------------
    if args.to_spotify_playlist or args.to_spotify_liked:
        from .commands.to_spotify_sync import run_to_spotify_sync

        run_to_spotify_sync(ctx)
        return

    # --- Tidal / Spotify → YT Music -----------------------------------------
    if args.to_ytmusic_playlist or args.to_ytmusic_liked:
        from .commands.to_ytmusic_sync import run_to_ytmusic_sync

        run_to_ytmusic_sync(ctx)
        return

    # --- Spotify: list playlists (st route source picker) --------------------
    if args.spotify_list:
        from .commands.spotify_list import run_list

        run_list(ctx)
        return

    # --- Default: Spotify → Tidal -------------------------------------------
    from .commands.spotify_sync import run_spotify_sync

    run_spotify_sync(ctx)
