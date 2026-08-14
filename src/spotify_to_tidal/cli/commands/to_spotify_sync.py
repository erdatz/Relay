"""``--to-spotify-*`` command (Tidal → Spotify, YT Music → Spotify).

Opens the source session (Tidal single account, or YT Music) and the
destination Spotify account, matches the source playlist / favorites
against Spotify search, and appends the matches to a destination
playlist resolved by name. Exits with exactly one ``SUMMARY <json>``
line on stdout.

Matcher rollout (Phase 5): the per-route ``matching.mode`` config flag
selects ``legacy`` (default), ``shadow`` (observe v2, legacy writes) or
``v2`` (v2 decides). Shadow observations are exported as NDJSON next to
the run when any were collected.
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
    DEFAULT_V2_CACHE_PATH,
    V2MatchAuthority,
    build_destination_matcher,
)
from ...services.shadow_matching import ShadowMatchRunner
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
    v2_cache: MatchCacheV2 | None = None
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
        route = f"{args.to_spotify_source}_to_spotify"
        mode = ctx.config.matching_mode(route)
        if mode in {"shadow", "v2"}:
            v2_cache = MatchCacheV2(DEFAULT_V2_CACHE_PATH)
        matcher = build_destination_matcher(
            route=route,
            mode=mode,
            target_session=target_spotify,
            cache=v2_cache,
        )
        stats = sync_to_spotify_wrapper(
            args.to_spotify_source,
            source_session,
            target_spotify,
            source_ref,
            args.to_spotify_target_name,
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
