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
The track loop is fanned out across a thread pool because every
iteration is dominated by network I/O. A ``ThreadPoolExecutor`` with
:data:`_ANALYZE_WORKERS` workers turns a 200-track sync from a
serial 200×(~1.5 s) into something closer to ``ceil(200/workers) × 1.5 s``,
and the artificial ``time.sleep`` calls of the legacy implementation
have been removed (the Tidal search itself is the rate-limiting step).
"""

from __future__ import annotations

import asyncio
import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import time
from typing import Callable

import requests
import tidalapi
from tidalapi.exceptions import TooManyRequests

from ..domain.exports import write_match_csv, write_not_found_txt
from ..domain.matching.junk_filter import JUNK_PATTERNS, is_junk_title
from ..domain.matching.ytmusic_tidal import SCORE_THRESHOLD
from ..infrastructure.cache import (
    MatchFailureDatabase,
    TrackMatchCache,
    get_default_caches,
)
from ..infrastructure.adaptive_request_governor import AdaptiveRequestGovernor
from ..providers.tidal import add_multiple_tracks_to_playlist
from ..providers.ytmusic import (
    LIKED_SONGS_ID,
    SearchStats,
    get_playlist_metadata,
    get_playlist_tracks,
    search_tidal_candidates,
    yt_artist_names,
    yt_duration_ms,
)
from ..providers.ytmusic.search import StrategyTelemetry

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
    tidal_session: tidalapi.Session,
    skip_junk: bool,
    *,
    stats: SearchStats | None = None,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
) -> tuple[dict, bool]:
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
    try:
        candidates = search_tidal_candidates(
            tidal_session,
            yt_track,
            telemetry=telemetry,
            stats=stats,
            request_governor=request_governor,
        )
    except (TooManyRequests, requests.RequestException) as error:
        log.warning("Tidal is temporarily unavailable for %r: %s", yt_title, error)
        return {**base, "reason": "tidal-unavailable"}, False
    if candidates and candidates[0][0] >= SCORE_THRESHOLD:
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
        reason = f"low-score ({candidates[0][0]:.1f} < {SCORE_THRESHOLD})"
    if failure_cache is not None and yt_id:
        failure_cache.cache_match_failure(yt_id)
    return {**base, "reason": reason}, False


# ---------------------------------------------------------------------------
# Analyze — preview without writing to Tidal
# ---------------------------------------------------------------------------
def analyze_ytmusic_against_tidal(
    yt_session,
    tidal_session: tidalapi.Session,
    playlist_id: str,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    skip_junk: bool = True,
    max_workers: int | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
) -> tuple[list[dict], list[dict], dict]:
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

    # Results keyed by playlist index so the final order is deterministic.
    results: list[tuple[dict, bool] | None] = [None] * total

    if total:
        workers = max_workers or _ANALYZE_WORKERS
        with ThreadPoolExecutor(max_workers=workers) as pool:
            future_to_index = {
                pool.submit(
                    _process_one_track,
                    yt_track,
                    tidal_session,
                    skip_junk,
                    stats=search_stats,
                    track_cache=track_cache,
                    failure_cache=failure_cache,
                    request_governor=request_governor,
                ): idx
                for idx, yt_track in enumerate(yt_tracks)
            }
            done = 0
            for fut in as_completed(future_to_index):
                idx = future_to_index[fut]
                try:
                    results[idx] = fut.result()
                except Exception as e:  # noqa: BLE001
                    # Never let a single bad track abort the whole sync.
                    results[idx] = (
                        {
                            "yt_id": yt_tracks[idx].get("videoId", ""),
                            "yt_title": yt_tracks[idx].get("title", "Unknown"),
                            "yt_artists": yt_artist_names(yt_tracks[idx]),
                            "yt_url": f"https://music.youtube.com/watch?v={yt_tracks[idx].get('videoId','')}",
                            "yt_duration": yt_duration_ms(yt_tracks[idx]),
                            "reason": f"error: {e}",
                        },
                        False,
                    )
                done += 1
                if progress_callback:
                    progress_callback(done, total, results[idx][0])

    matched: list[dict] = []
    not_found: list[dict] = []
    for entry in results:
        if entry is None:
            continue
        record, is_matched = entry
        (matched if is_matched else not_found).append(record)

    elapsed = time.time() - started
    stats: dict = {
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
    yt_session,
    tidal_session: tidalapi.Session,
    playlist_id: str,
    target_playlist_name: str | None = None,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
) -> tuple[list[dict], list[dict], dict, tidalapi.UserPlaylist]:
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
        )
    )


async def sync_ytmusic_to_tidal(
    yt_session,
    tidal_session: tidalapi.Session,
    playlist_id: str,
    target_playlist_name: str | None = None,
    output_dir: str = ".",
    progress_callback: Callable[[int, int, dict], None] | None = None,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    request_governor: AdaptiveRequestGovernor | None = None,
) -> tuple[list[dict], list[dict], dict, tidalapi.UserPlaylist]:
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
    )

    unavailable = int(stats.get("tidal_unavailable", 0))
    if unavailable:
        raise RuntimeError(
            f"Tidal remained unavailable for {unavailable} track(s); "
            "no playlist changes were made"
        )

    try:
        if request_governor is None:
            existing = await asyncio.to_thread(tidal_session.user.playlists)
        else:
            existing = await asyncio.to_thread(
                request_governor.call, tidal_session.user.playlists
            )
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            "Could not list Tidal playlists; refusing to create a "
            f"duplicate playlist: {e}"
        ) from e
    target = next((p for p in existing if p.name == target_name), None)

    existing_track_ids: set[int] = set()
    if target is None:
        description = (
            f"Imported from YouTube Music "
            f"({stats['matched']}/{stats['total']} tracks)"
        )
        if request_governor is None:
            target = await asyncio.to_thread(
                tidal_session.user.create_playlist,
                target_name,
                description,
            )
        else:
            target = await asyncio.to_thread(
                request_governor.call,
                tidal_session.user.create_playlist,
                target_name,
                description,
            )
    else:
        try:
            if request_governor is None:
                existing_tracks = await asyncio.to_thread(target.tracks)
            else:
                existing_tracks = await asyncio.to_thread(
                    request_governor.call, target.tracks
                )
            existing_track_ids = {t.id for t in existing_tracks}
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(
                "Could not load existing tracks from target playlist "
                f"{target.name!r}; refusing to re-add duplicates: {e}"
            ) from e

    if matched:
        tidal_ids = [
            m["tidal_id"]
            for m in matched
            if m.get("tidal_id") and m["tidal_id"] not in existing_track_ids
        ]
        if tidal_ids:
            if request_governor is None:
                await asyncio.to_thread(
                    add_multiple_tracks_to_playlist, target, tidal_ids
                )
            else:
                await asyncio.to_thread(
                    add_multiple_tracks_to_playlist,
                    target,
                    tidal_ids,
                    request_governor=request_governor,
                )

    return matched, not_found, stats, target
