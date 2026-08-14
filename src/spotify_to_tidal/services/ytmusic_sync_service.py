"""YouTube Music → Tidal sync service.

The legacy ``ytmusic.py`` mixed pure scoring, adapters, network search
and orchestration. Here only the orchestration lives:

* :func:`analyze_ytmusic_against_tidal` — preview matches + write
  CSV/TXT exports (without touching the user's Tidal library).
* :func:`sync_ytmusic_to_tidal_wrapper` — analyze + create-or-find
  the destination playlist + add tracks.
* :func:`load_progress` / :func:`save_progress` — small helpers for
  resumable long imports.

Performance
-----------
The track loop is fanned out through the shared pipeline skeleton
(:func:`services.pipeline.run_thread_batch` with :data:`_ANALYZE_WORKERS`
workers); every worker is a thread because each iteration is dominated by
network I/O. That turns a 200-track sync from a serial 200×(~1.5 s) into
something closer to ``ceil(200/workers) × 1.5 s``, and the artificial
``time.sleep`` calls of the legacy implementation have been removed (the
Tidal search itself is the rate-limiting step).
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import time
from typing import TYPE_CHECKING, Any, Callable

from ..domain.exports import write_match_csv, write_not_found_txt
from ..domain.matching.config import DEFAULT_MATCHING_CONFIG, MatchingConfig
from ..domain.matching.junk_filter import JUNK_PATTERNS, is_junk_title
from ..domain.matching.track_tokens import from_ytmusic
from ..domain.matching.ytmusic_tidal import SCORE_THRESHOLD
from ..domain.models import SyncResult, TrackRecord
from ..infrastructure.cache import (
    MatchFailureDatabase,
    TrackMatchCache,
    get_default_caches,
)
from ..infrastructure.adaptive_request_governor import (
    AdaptiveRequestGovernor,
    AsyncGovernor,
)
from ..providers.ytmusic import (
    LIKED_SONGS_ID,
    SearchStats,
    TIDAL_NETWORK_ERRORS,
    get_playlist_metadata,
    get_playlist_tracks,
    search_tidal_candidates,
    yt_artist_names,
    yt_duration_ms,
)
from ..providers.ytmusic.search import StrategyTelemetry
from .matcher_activation import MatchAuthority
from .pipeline import run_thread_batch
from .protocols import TidalSession, YTMusicSession
from .shadow_matching import ShadowMatchRunner, track_identity_from_source
from .tidal_destination import add_missing_tracks, dedupe_ids, find_or_create_playlist

if TYPE_CHECKING:
    import tidalapi

__all__ = [
    "LIKED_SONGS_ID",
    "SCORE_THRESHOLD",
    "DEFAULT_PROGRESS_FILE",
    "analyze_ytmusic_against_tidal",
    "sync_ytmusic_to_tidal",
    "sync_ytmusic_to_tidal_wrapper",
    "load_progress",
    "save_progress",
    # Re-exported for the CLI (kept here so callers don't have to
    # import three different submodules just to render the preview).
    "write_match_csv",
    "write_not_found_txt",
]

log = logging.getLogger(__name__)


DEFAULT_PROGRESS_FILE = "ytmusic_progress.json"

# Number of YT tracks searched in parallel. Each worker is mostly
# blocked on Tidal HTTP latency, so values above the underlying
# search-thread pool (4) saturate the API; 4 is a sweet spot that
# delivers ~4× speedup without risking 429s.
_ANALYZE_WORKERS = 4


# ---------------------------------------------------------------------------
# Progress tracking (for resumable long imports)
# ---------------------------------------------------------------------------
def load_progress(path: str = DEFAULT_PROGRESS_FILE) -> dict:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_progress(progress: dict, path: str = DEFAULT_PROGRESS_FILE) -> None:
    with Path(path).open("w", encoding="utf-8") as f:
        json.dump(progress, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------
def _process_one_track(
    yt_track: dict,
    tidal_session: TidalSession,
    skip_junk: bool,
    *,
    stats: SearchStats | None = None,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
    matching_config: MatchingConfig | None = None,
) -> tuple[TrackRecord, bool]:
    """Score a single YT track. Returns ``(record, is_matched)``.

    Pure CPU+network per track; no shared mutable state — safe to call
    from a worker thread.

    Cache behaviour
    ---------------
    If ``track_cache`` and ``failure_cache`` are provided, the function
    short-circuits in two cases:

    1. ``track_cache.get(yt_id)`` returns a Tidal id → use it directly,
       skip the search. The cached result is treated as a hit even if
       the user re-runs the same playlist the next day.
    2. ``failure_cache.has_match_failure(yt_id)`` is True → skip the
       search and return a not-found record with reason "cached-failure".
       The ``bulk_load_active`` mirror should already be warm (the
       caller is expected to call it once before submitting tracks).

    On success the match is written to ``track_cache`` and the failure
    cache entry is purged. On miss the failure is written to the
    failure cache (which suppresses retries with exponential backoff,
    capped at 7 days).
    """
    yt_id = yt_track.get("videoId", "")
    yt_title = yt_track.get("title", "Unknown")
    yt_artists = yt_artist_names(yt_track)
    yt_url = f"https://music.youtube.com/watch?v={yt_id}"
    yt_dur = yt_duration_ms(yt_track)

    base = {
        "yt_id": yt_id,
        "yt_title": yt_title,
        "yt_artists": yt_artists,
        "yt_url": yt_url,
        "yt_duration": yt_dur,
    }

    if skip_junk and is_junk_title(yt_title, JUNK_PATTERNS):
        return {**base, "reason": "junk-pattern in source title"}, False

    # Cache fast paths (skip the network entirely when we already know
    # the answer from a previous run).
    if yt_id and failure_cache is not None and failure_cache.has_match_failure(yt_id):
        return {**base, "reason": "cached-failure"}, False

    if yt_id and track_cache is not None:
        cached_tidal_id = track_cache.get(yt_id)
        if cached_tidal_id is not None:
            # Track cache hit: we know the Tidal id but not the
            # title/artist/url (the cache only stores ids). Return a
            # record with just the id; downstream code uses it to
            # add the track to the Tidal playlist. The Tidal-side
            # metadata gets re-resolved by ``add_multiple_tracks_to_playlist``
            # which only needs the id.
            return (
                {
                    **base,
                    "tidal_id": cached_tidal_id,
                    "tidal_title": "",
                    "tidal_artist": "",
                    "tidal_url": "",
                    "score": 0.0,
                },
                True,
            )

    telemetry = StrategyTelemetry()
    threshold = (matching_config or DEFAULT_MATCHING_CONFIG).yt_score_threshold
    try:
        candidates = search_tidal_candidates(
            tidal_session,
            yt_track,
            telemetry=telemetry,
            stats=stats,
            request_governor=request_governor,
            score_threshold=threshold,
        )
    except TIDAL_NETWORK_ERRORS as error:
        log.warning("Tidal is temporarily unavailable for %r: %s", yt_title, error)
        return {**base, "reason": "tidal-unavailable"}, False
    if candidates and candidates[0][0] >= threshold:
        score, tidal_track = candidates[0]
        artist_obj = getattr(tidal_track, "artist", None)
        if track_cache is not None and yt_id:
            track_cache.insert((yt_id, tidal_track.id))
        if failure_cache is not None and yt_id:
            failure_cache.remove_match_failure(yt_id)
        return (
            {
                **base,
                "tidal_id": tidal_track.id,
                "tidal_title": tidal_track.name,
                "tidal_artist": artist_obj.name if artist_obj else "",
                "tidal_url": getattr(tidal_track, "share_url", None) or "",
                "score": round(score, 2),
            },
            True,
        )

    if telemetry.search_errors:
        # Tidal search failed (network) — do not write a negative cache
        # entry for what may be a transient outage.
        return {**base, "reason": "tidal-unavailable"}, False

    reason = "no-candidates"
    if candidates:
        reason = f"low-score ({candidates[0][0]:.1f} < {threshold})"
    if failure_cache is not None and yt_id:
        failure_cache.cache_match_failure(yt_id)
    return {**base, "reason": reason}, False


# ---------------------------------------------------------------------------
# Analyze — preview without writing to Tidal
# ---------------------------------------------------------------------------
def analyze_ytmusic_against_tidal(
    yt_session: YTMusicSession,
    tidal_session: TidalSession,
    playlist_id: str,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    skip_junk: bool = True,
    max_workers: int | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
    matching_config: MatchingConfig | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> tuple[list[TrackRecord], list[TrackRecord], SyncResult]:
    """Match every YT Music track against Tidal without creating a playlist.

    Returns ``(matched, not_found, stats)``. Writes a CSV + TXT export
    to ``output_dir`` unless it is the empty string.

    Tracks are processed in parallel using a thread pool (see
    :data:`_ANALYZE_WORKERS`). The output lists preserve the original
    playlist order regardless of completion order.

    ``track_cache`` and ``failure_cache`` are optional. When provided,
    the analyzer consults them before issuing any Tidal search and
    writes the result back at the end of each track. Passing
    ``None`` for both is equivalent to a no-op (the original
    uncached behaviour) — useful for tests or one-off runs.

    When neither cache is provided, the function falls back to the
    process-wide defaults from :func:`get_default_caches` so the
    CLI gets persistent caching for free.
    """
    if track_cache is None and failure_cache is None:
        default_failure, default_track = get_default_caches()
        track_cache = track_cache or default_track
        failure_cache = failure_cache or default_failure

    yt_tracks = get_playlist_tracks(yt_session, playlist_id)
    total = len(yt_tracks)
    started = time.time()

    # Warm the failure-cache mirror in one SELECT so every
    # ``has_match_failure`` below is an O(1) set lookup instead of a
    # per-track SQL query.
    if failure_cache is not None:
        failure_cache.bulk_load_active()

    # Per-playlist search telemetry — ``tracks_searched`` reflects every
    # call to search_tidal_candidates (junk-skipped tracks excluded).
    search_stats = SearchStats()

    results: list[tuple[TrackRecord, bool]] = []

    if total:
        workers = max_workers or _ANALYZE_WORKERS

        def _error_record(track: dict, exc: BaseException) -> TrackRecord:
            return {
                "yt_id": track.get("videoId", ""),
                "yt_title": track.get("title", "Unknown"),
                "yt_artists": yt_artist_names(track),
                "yt_url": (
                    f"https://music.youtube.com/watch?v={track.get('videoId', '')}"
                ),
                "yt_duration": yt_duration_ms(track),
                "reason": f"error: {exc}",
            }

        def _on_result(idx: int, result: Any, done: int) -> None:
            if isinstance(result, BaseException):
                record = _error_record(yt_tracks[idx], result)
            else:
                record, _is_matched = result
            if progress_callback:
                progress_callback(done, total, record)

        def _observe_shadow(track: dict, legacy_target_id: object | None) -> None:
            if shadow_runner is None:
                return
            try:
                asyncio.run(
                    shadow_runner.observe(
                        source_track=track_identity_from_source(
                            "ytmusic", track, from_ytmusic(track)
                        ),
                        target_provider="tidal",
                        legacy_target_id=legacy_target_id,
                    )
                )
            except Exception:  # noqa: BLE001 — shadow can never affect legacy
                log.warning(
                    "Shadow matching failed for ytmusic:%s",
                    track.get("videoId", ""),
                    exc_info=True,
                )

        def _decide_v2(track: dict) -> tuple[TrackRecord, bool]:
            """Authoritative v2 decision for one YT track (thread-safe via
            a fresh event loop per worker, like shadow)."""
            yt_id = track.get("videoId", "")
            yt_title = track.get("title", "Unknown")
            yt_artists = yt_artist_names(track)
            base = {
                "yt_id": yt_id,
                "yt_title": yt_title,
                "yt_artists": yt_artists,
                "yt_url": f"https://music.youtube.com/watch?v={yt_id}",
                "yt_duration": yt_duration_ms(track),
            }
            if skip_junk and is_junk_title(yt_title, JUNK_PATTERNS):
                return {**base, "reason": "junk-pattern in source title"}, False
            try:
                decision = asyncio.run(
                    authority.decide(
                        track_identity_from_source(
                            "ytmusic", track, from_ytmusic(track)
                        ),
                        "tidal",
                    )
                )
            except Exception:  # noqa: BLE001 — per-track isolation
                log.warning(
                    "v2 matching failed for ytmusic:%s",
                    yt_id,
                    exc_info=True,
                )
                return {**base, "reason": "v2-error"}, False
            if decision.status in {"exact", "matched"} and decision.selected:
                tidal_id = decision.selected.native_id
                if yt_id and track_cache is not None:
                    track_cache.insert((yt_id, tidal_id))
                if yt_id and failure_cache is not None:
                    failure_cache.remove_match_failure(yt_id)
                return (
                    {
                        **base,
                        "tidal_id": tidal_id,
                        "tidal_title": decision.selected.title,
                        "tidal_artist": ", ".join(decision.selected.artists),
                        "tidal_url": "",
                        "score": round(decision.top1_score or 0.0, 2),
                    },
                    True,
                )
            return {**base, "reason": "v2-not-found"}, False

        def _process_with_shadow(
            track: dict, _limiter: object | None
        ) -> tuple[TrackRecord, bool]:
            if authority is not None:
                return _decide_v2(track)
            try:
                result = _process_one_track(
                    track,
                    tidal_session,
                    skip_junk,
                    stats=search_stats,
                    track_cache=track_cache,
                    failure_cache=failure_cache,
                    request_governor=request_governor,
                    matching_config=matching_config,
                )
            except Exception:  # noqa: BLE001 — preserve legacy per-track isolation
                _observe_shadow(track, None)
                raise
            record, is_matched = result
            _observe_shadow(
                track,
                record.get("tidal_id") if is_matched else None,
            )
            return result

        # Fan-out gobernado compartido (services.pipeline, variante síncrona):
        # mismo orden, aislamiento de errores y callback de progreso por
        # track que el ThreadPoolExecutor legacy. El scoring/search es
        # síncrono y el governor adaptativo gobierna cada llamada Tidal.
        results = run_thread_batch(
            yt_tracks,
            _process_with_shadow,
            max_workers=workers,
            on_result=_on_result,
        )

    matched: list[TrackRecord] = []
    not_found: list[TrackRecord] = []
    for idx, entry in enumerate(results):
        if isinstance(entry, BaseException):
            # Aislamiento: un track roto no aborta el sync; se reporta
            # como no encontrado con el error como razón.
            entry = (_error_record(yt_tracks[idx], entry), False)
        record, is_matched = entry
        (matched if is_matched else not_found).append(record)

    elapsed = time.time() - started
    stats: SyncResult = {
        "total": total,
        "matched": len(matched),
        "not_found": len(not_found),
        "tidal_unavailable": sum(
            1 for record in not_found
            if record.get("reason") == "tidal-unavailable"
        ),
        "duration_seconds": round(elapsed, 2),
    }
    if search_stats.tracks_searched:
        stats["by_strategy"] = dict(search_stats.by_strategy)
        stats["telemetry_searched"] = search_stats.tracks_searched
    if request_governor is not None:
        stats["tidal_governor"] = request_governor.snapshot()

    if output_dir:
        pl_meta = get_playlist_metadata(yt_session, playlist_id)
        pl_name = pl_meta.get("name") or "playlist"
        write_match_csv(matched, not_found, pl_name, output_dir)
        write_not_found_txt(not_found, pl_name, output_dir)

    return matched, not_found, stats


# ---------------------------------------------------------------------------
# Sync wrapper — analyze + create/find + add tracks (deduplicated)
# ---------------------------------------------------------------------------
def sync_ytmusic_to_tidal_wrapper(
    yt_session: YTMusicSession,
    tidal_session: TidalSession,
    playlist_id: str,
    target_playlist_name: str | None = None,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
    matching_config: MatchingConfig | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> tuple[list[TrackRecord], list[TrackRecord], SyncResult, tidalapi.UserPlaylist]:
    """Sync (sync API). Use :func:`sync_ytmusic_to_tidal` for the async variant.

    Caches are passed through to :func:`analyze_ytmusic_against_tidal` —
    pass them explicitly if you want isolated caches (tests, parallel
    syncs). When both are ``None`` the process-wide defaults are used.
    """
    return asyncio.run(
        sync_ytmusic_to_tidal(
            yt_session,
            tidal_session,
            playlist_id,
            target_playlist_name=target_playlist_name,
            output_dir=output_dir,
            progress_callback=progress_callback,
            track_cache=track_cache,
            failure_cache=failure_cache,
            request_governor=request_governor,
            matching_config=matching_config,
            shadow_runner=shadow_runner,
            authority=authority,
        )
    )


async def sync_ytmusic_to_tidal(
    yt_session: YTMusicSession,
    tidal_session: TidalSession,
    playlist_id: str,
    target_playlist_name: str | None = None,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
    matching_config: MatchingConfig | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> tuple[list[TrackRecord], list[TrackRecord], SyncResult, tidalapi.UserPlaylist]:
    """Analyze + create/find Tidal playlist + add matched tracks (dedup-aware)."""
    pl_meta = get_playlist_metadata(yt_session, playlist_id)
    pl_name = pl_meta.get("name") or "playlist"
    target_name = (target_playlist_name or pl_name).strip() or pl_name

    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt_session,
        tidal_session,
        playlist_id,
        output_dir=output_dir,
        progress_callback=progress_callback,
        track_cache=track_cache,
        failure_cache=failure_cache,
        request_governor=request_governor,
        matching_config=matching_config,
        shadow_runner=shadow_runner,
        authority=authority,
    )

    unavailable = int(stats.get("tidal_unavailable", 0))
    if unavailable:
        raise RuntimeError(
            f"Tidal remained unavailable for {unavailable} track(s); "
            "no playlist changes were made"
        )

    description = (
        f"Imported from YouTube Music "
        f"({stats['matched']}/{stats['total']} tracks)"
    )
    # The destination helpers use the async governor interface; the sync
    # adaptive governor is wrapped so the search pipeline (thread pool)
    # keeps using it directly and the destination sees the same instance.
    dest_governor = (
        AsyncGovernor(request_governor) if request_governor is not None else None
    )
    target, existing_tracks = await find_or_create_playlist(
        tidal_session,
        target_name,
        description,
        request_governor=dest_governor,
        wrap_errors=True,
    )
    existing_track_ids = {t.id for t in existing_tracks}

    if matched:
        tidal_ids = dedupe_ids(
            [m["tidal_id"] for m in matched if m.get("tidal_id")],
            existing_track_ids,
        )
        if tidal_ids:
            await add_missing_tracks(
                target, tidal_ids, request_governor=dest_governor
            )

    return matched, not_found, stats, target
