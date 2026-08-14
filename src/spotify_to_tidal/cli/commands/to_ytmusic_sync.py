"""``--to-ytmusic-*`` command (Tidal → YT Music, Spotify → YT Music).

Opens the source session (Tidal single account, or Spotify) and the YT
Music destination session, matches the source playlist / favorites
against YT Music song search, and appends the matches to a destination
playlist resolved by name. The destination requires the manual
(browser-headers) YT Music session — a read-only Google OAuth session
fails fast with a clear error. Exits with exactly one ``SUMMARY`` line.

Matcher rollout (Phase 5): the per-route ``matching.mode`` config flag
selects ``legacy`` (default) or ``shadow`` for these routes. Shadow
observations are exported as NDJSON next to the run when any were
collected.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from ...infrastructure.cache import get_default_caches
from ...infrastructure.matching_cache_v2 import MatchCacheV2
from ...providers.spotify import open_spotify_session
from ...providers.tidal import open_tidal_session
from ...providers.ytmusic import open_ytmusic_session
from ...services.matcher_activation import (
    V2MatchAuthority,
    build_destination_matcher,
)
from ...services.shadow_matching import ShadowMatchRunner
from ...services.spotify_copy_service import SPOTIFY_LIKED_SENTINEL
from ...services.tidal_copy_service import FAVORITES_SENTINEL
from ...services.ytmusic_destination_sync_service import sync_to_ytmusic_wrapper
from ..formatters import emit_summary
from .tidal_copy import cancel_requested

__all__ = ["run_to_ytmusic_sync"]

SOURCES = ("tidal", "spotify")


def _resolve_source_ref(args) -> str:
    if args.to_ytmusic_liked:
        return (
            FAVORITES_SENTINEL
            if args.to_ytmusic_source == "tidal"
            else SPOTIFY_LIKED_SENTINEL
        )
    ref = (args.to_ytmusic_playlist or "").strip()
    if not ref:
        raise ValueError("Falta la playlist origen (--to-ytmusic-playlist)")
    return ref


def run_to_ytmusic_sync(ctx) -> None:
    args = ctx.args
    if args.to_ytmusic_source not in SOURCES:
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit("--to-ytmusic-source debe ser 'tidal' o 'spotify'")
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
    v2_cache: MatchCacheV2 | None = None
    try:
        source_ref = _resolve_source_ref(args)
        if args.to_ytmusic_source == "tidal":
            source_session = open_tidal_session()
        else:
            source_session = open_spotify_session(config_spotify)
        yt_session = open_ytmusic_session(
            ctx.ytmusic_headers,
            ctx.ytmusic_user,
            ctx.ytmusic_client_id,
            ctx.ytmusic_client_secret,
        )
        failure_cache, match_cache = get_default_caches()
        route = f"{args.to_ytmusic_source}_to_ytmusic"
        mode = ctx.config.matching_mode(route)
        if mode in {"shadow", "v2"}:
            v2_cache = MatchCacheV2(".match-cache-v2.db")
        matcher = build_destination_matcher(
            route=route,
            mode=mode,
            target_session=yt_session,
            cache=v2_cache,
        )
        stats = sync_to_ytmusic_wrapper(
            args.to_ytmusic_source,
            source_session,
            yt_session,
            source_ref,
            args.to_ytmusic_target_name,
            failure_cache=failure_cache,
            match_cache=match_cache,
            cancel_check=cancel_requested,
            shadow_runner=(
                matcher if isinstance(matcher, ShadowMatchRunner) else None
            ),
            authority=matcher if isinstance(matcher, V2MatchAuthority) else None,
        )
    except Exception as e:  # noqa: BLE001
        if v2_cache is not None:
            v2_cache.close()
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(str(e))

    if v2_cache is not None:
        v2_cache.close()
    if isinstance(matcher, ShadowMatchRunner):
        _export_shadow_snapshot(matcher, route)
    elapsed = max(time.monotonic() - start, 1e-9)
    emit_summary(stats, elapsed, status="ok")


def _export_shadow_snapshot(runner: ShadowMatchRunner, route: str) -> None:
    """Persist collected shadow comparisons as NDJSON next to the run."""
    snapshot = runner.collector.snapshot()
    if not snapshot.comparisons:
        return
    export_path = Path(f"shadow-{route}.ndjson")
    export_path.write_text(snapshot.to_ndjson(), encoding="utf-8")
    print(
        f"Shadow observations written to: {export_path} "
        f"({len(snapshot.comparisons)} tracks)",
        file=sys.stderr,
    )
