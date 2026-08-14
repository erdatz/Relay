"""``--to-spotify-*`` command (Tidal → Spotify, YT Music → Spotify).

Opens the source session (Tidal single account, or YT Music) and the
destination Spotify account, matches the source playlist / favorites
against Spotify search, and appends the matches to a destination
playlist resolved by name. Exits with exactly one ``SUMMARY <json>``
line on stdout.
"""

from __future__ import annotations

import sys
import time

from ...infrastructure.cache import get_default_caches
from ...providers.spotify import open_spotify_session
from ...providers.tidal import open_tidal_session
from ...providers.ytmusic import open_ytmusic_session
from ...services.spotify_destination_sync_service import sync_to_spotify_wrapper
from ...services.tidal_copy_service import FAVORITES_SENTINEL
from ..formatters import emit_summary
from .tidal_copy import cancel_requested

__all__ = ["run_to_spotify_sync"]

SOURCES = ("tidal", "ytmusic")


def _resolve_source_ref(args) -> str:
    if args.to_spotify_liked:
        return FAVORITES_SENTINEL if args.to_spotify_source == "tidal" else "LM"
    ref = (args.to_spotify_playlist or "").strip()
    if not ref:
        raise ValueError("Falta la playlist origen (--to-spotify-playlist)")
    return ref


def run_to_spotify_sync(ctx) -> None:
    args = ctx.args
    if args.to_spotify_source not in SOURCES:
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit("--to-spotify-source debe ser 'tidal' o 'ytmusic'")
    config_spotify = ctx.config.spotify
    if not config_spotify:
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(
            "config.yml does not contain a 'spotify' section. "
            "Copy example_config.yml and fill in your credentials."
        )

    start = time.monotonic()
    try:
        source_ref = _resolve_source_ref(args)
        if args.to_spotify_source == "tidal":
            source_session = open_tidal_session()
        else:
            source_session = open_ytmusic_session(
                ctx.ytmusic_headers,
                ctx.ytmusic_user,
                ctx.ytmusic_client_id,
                ctx.ytmusic_client_secret,
            )
        target_spotify = open_spotify_session(config_spotify)
        failure_cache, match_cache = get_default_caches()
        stats = sync_to_spotify_wrapper(
            args.to_spotify_source,
            source_session,
            target_spotify,
            source_ref,
            args.to_spotify_target_name,
            failure_cache=failure_cache,
            match_cache=match_cache,
            cancel_check=cancel_requested,
        )
    except Exception as e:  # noqa: BLE001
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(str(e))

    elapsed = max(time.monotonic() - start, 1e-9)
    emit_summary(stats, elapsed, status="ok")
