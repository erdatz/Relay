"""Destination sync service: any source → YT Music playlist.

Serves the Tidal → YT Music and Spotify → YT Music routes. Source tracks
are loaded from the source service (favorites or a named playlist),
matched against YT Music search candidates (``ytmusicapi`` song search)
with the generic matcher, and the matches are appended to a destination
playlist resolved by name (reused or created).

The destination requires a **manual** (browser-headers) ytmusicapi
session: the official YouTube Data OAuth is read-only and cannot create
playlists. A read-only session fails fast with
:class:`~..providers.ytmusic.destination.YtMusicWriteError` instead of
failing halfway through the sync.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable

from ..domain.exports import write_not_found_txt
from ..domain.matching.track_tokens import TrackTokens, from_spotify, from_tidal, from_ytmusic
from ..domain.models import SyncResult
from ..infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from ..infrastructure.retry import repeat_on_request_error
from ..providers.spotify import fetch_favorite_tracks, fetch_playlist_tracks
from ..providers.tidal import get_all_favorites, get_all_playlist_tracks, get_all_playlists
from ..providers.ytmusic import get_playlist_tracks
from ..providers.ytmusic.destination import (
    YtMusicWriteError,
    add_track_to_playlist,
    find_or_create_playlist_by_name,
    playlist_track_video_ids,
    require_manual_session,
    search_ytmusic_songs,
)
from .matching_runner import find_best_candidate
from .matcher_activation import MatchAuthority
from .pipeline import BatchCancelled, run_governed_batch
from .shadow_matching import ShadowMatchRunner, track_identity_from_source
from .spotify_copy_service import SPOTIFY_LIKED_SENTINEL
from .tidal_copy_service import FAVORITES_SENTINEL
from .tidal_destination import emit_progress

__all__ = ["sync_to_ytmusic", "sync_to_ytmusic_wrapper"]

log = logging.getLogger(__name__)

# ytmusicapi is lenient about write bursts, but keep the writes serialised
# enough to avoid tripping its session guard.
ADD_MAX_CONCURRENCY = 2


# ---------------------------------------------------------------------------
# Source loading
# ---------------------------------------------------------------------------
async def _load_tidal(source_session, source_ref: str) -> tuple[list, str]:
    if source_ref == FAVORITES_SENTINEL:
        log.info("Loading favorite tracks from source Tidal account...")
        tracks = await get_all_favorites(source_session.user.favorites, order="DATE")
        return tracks, FAVORITES_SENTINEL
    log.info("Loading playlists from source Tidal account...")
    playlists = await get_all_playlists(source_session.user)
    playlist = next((p for p in playlists if p.name == source_ref), None)
    if playlist is None:
        raise ValueError(f"Source playlist '{source_ref}' not found")
    log.info("Loading tracks from source playlist '%s'", playlist.name)
    tracks = await get_all_playlist_tracks(playlist)
    return tracks, playlist.name


async def _load_spotify(source_session, source_ref: str) -> tuple[list, str]:
    if source_ref == SPOTIFY_LIKED_SENTINEL:
        log.info("Loading liked songs from source Spotify account...")
        tracks = await fetch_favorite_tracks(source_session)
        return tracks, SPOTIFY_LIKED_SENTINEL
    log.info("Loading tracks from source Spotify playlist '%s'...", source_ref)
    tracks = await fetch_playlist_tracks(
        source_session, {"id": source_ref, "name": source_ref}
    )
    return tracks, source_ref


async def _load_source(
    source_kind: str, source_session, source_ref: str
) -> tuple[list, str]:
    if source_kind == "tidal":
        return await _load_tidal(source_session, source_ref)
    if source_kind == "spotify":
        return await _load_spotify(source_session, source_ref)
    raise ValueError(f"Unknown source kind: {source_kind}")


def _tokens_fn(source_kind: str) -> Callable[[object], TrackTokens]:
    if source_kind == "tidal":
        return from_tidal
    if source_kind == "spotify":
        return from_spotify
    raise ValueError(f"Unknown source kind: {source_kind}")


# ---------------------------------------------------------------------------
# Match + add
# ---------------------------------------------------------------------------
def _not_found_record(tokens: TrackTokens) -> dict:
    return {
        "source_id": tokens.source_id or "",
        "source_artists": list(tokens.artists) or ["Unknown Artist"],
        "source_title": tokens.title or "Unknown Track",
    }


def _write_not_found(records: list[dict], label: str) -> None:
    """Export the not-found records (TXT + console line). No-op when empty."""
    if not records:
        return
    write_not_found_txt(records, label, output_dir=".")
    print(f"{len(records)} tracks not found", file=sys.stderr, flush=True)


async def _match_phase(
    source_tracks: list,
    source_provider: str,
    tokens_fn: Callable[[object], TrackTokens],
    search_fn: Callable[[str], list[TrackTokens]],
    *,
    failure_cache: MatchFailureDatabase | None,
    match_cache: TrackMatchCache | None,
    cancel_check: Callable[[], bool] | None,
    shadow_runner: ShadowMatchRunner | None,
    authority: MatchAuthority | None,
) -> tuple[list[str], list[dict], bool]:
    matched_ids: list[str] = []
    not_found_records: list[dict] = []

    if failure_cache is not None:
        failure_cache.bulk_load_active()

    async def _worker(track, limiter) -> tuple[str, object]:
        tokens = tokens_fn(track)
        source_id = tokens.source_id or ""
        try:
            if authority is not None:
                decision = await authority.decide(
                    track_identity_from_source(source_provider, track, tokens),
                    "ytmusic",
                )
                if decision.status in {"exact", "matched"} and decision.selected:
                    v2_id = decision.selected.native_id
                    if match_cache is not None:
                        match_cache.insert((source_id, v2_id))
                    if failure_cache is not None and source_id:
                        failure_cache.remove_match_failure(source_id)
                    outcome = ("matched", v2_id)
                else:
                    outcome = ("not_found", None)
            elif match_cache is not None and source_id and match_cache.get(source_id):
                outcome = ("matched", match_cache.get(source_id))
            elif (
                failure_cache is not None
                and source_id
                and failure_cache.has_match_failure(source_id)
            ):
                outcome = ("not_found", None)
            else:
                best = await find_best_candidate(tokens, search_fn, limiter)
                if best is not None and best.source_id:
                    if match_cache is not None:
                        match_cache.insert((source_id, best.source_id))
                    outcome = ("matched", best.source_id)
                else:
                    if failure_cache is not None and source_id:
                        failure_cache.cache_match_failure(source_id)
                    outcome = ("not_found", None)
        except Exception:  # noqa: BLE001 — per-item isolation, counted as not found
            outcome = ("not_found", None)

        if shadow_runner is not None and authority is None:
            try:
                await shadow_runner.observe(
                    source_track=track_identity_from_source(
                        source_provider, track, tokens
                    ),
                    target_provider="ytmusic",
                    legacy_target_id=outcome[1],
                )
            except Exception:  # noqa: BLE001 — shadow can never affect legacy
                log.warning(
                    "Shadow matching failed for %s:%s",
                    source_provider,
                    source_id,
                    exc_info=True,
                )
        return outcome

    def _on_result(idx: int, result, done: int) -> None:
        kind, payload = result
        if isinstance(result, BaseException):
            return
        if kind == "matched" and payload:
            matched_ids.append(payload)
        else:
            not_found_records.append(_not_found_record(tokens_fn(source_tracks[idx])))
        if done % 5 == 0 or done == len(source_tracks):
            emit_progress(len(matched_ids), len(source_tracks), len(not_found_records))

    results = await run_governed_batch(
        source_tracks,
        _worker,
        max_concurrency=4,
        rate_limit=None,
        on_result=_on_result,
        cancel_check=cancel_check,
    )
    cancelled = any(isinstance(r, BatchCancelled) for r in results)
    return matched_ids, not_found_records, cancelled


async def _add_phase(
    yt_session,
    dest_id: str,
    video_ids: list[str],
    cancel_check: Callable[[], bool] | None,
) -> tuple[int, int, list[str]]:
    state = {"matched": 0, "not_found": 0}
    failed: list[str] = []

    async def _add_one(video_id: str, limiter) -> None:
        await repeat_on_request_error(
            lambda: asyncio.to_thread(add_track_to_playlist, yt_session, dest_id, video_id)
        )

    def _on_result(idx: int, result, done: int) -> None:
        if isinstance(result, BaseException):
            failed.append(video_ids[idx])
            state["not_found"] += 1
        else:
            state["matched"] += 1
        if done % 10 == 0 or done == len(video_ids):
            emit_progress(state["matched"], len(video_ids), state["not_found"])

    await run_governed_batch(
        video_ids,
        _add_one,
        max_concurrency=ADD_MAX_CONCURRENCY,
        rate_limit=None,
        on_result=_on_result,
        cancel_check=cancel_check,
    )
    return state["matched"], state["not_found"], failed


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
async def sync_to_ytmusic(
    source_kind: str,
    source_session,
    yt_session,
    source_ref: str,
    target_name: str | None,
    *,
    failure_cache: MatchFailureDatabase | None = None,
    match_cache: TrackMatchCache | None = None,
    cancel_check: Callable[[], bool] | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync a source playlist/favorites into a YT Music destination playlist."""
    # Fail fast on a read-only YouTube session (official OAuth).
    require_manual_session(yt_session)

    source_tracks, source_label = await _load_source(source_kind, source_session, source_ref)
    if not source_tracks:
        log.info("Source has no tracks; nothing to sync.")
        return {"total": 0, "matched": 0, "not_found": 0}

    name = (target_name or "").strip()
    if not name:
        raise ValueError("Falta el nombre de la playlist destino")
    dest_id = await asyncio.to_thread(
        find_or_create_playlist_by_name, yt_session, name, "Imported by Relay"
    )
    existing_ids = await asyncio.to_thread(playlist_track_video_ids, yt_session, dest_id)

    tokens_fn = _tokens_fn(source_kind)

    async def search_fn(query: str) -> list[TrackTokens]:
        results = await asyncio.to_thread(search_ytmusic_songs, yt_session, query, limit=5)
        return [from_ytmusic(t) for t in results]

    matched_ids, not_found_records, cancelled = await _match_phase(
        source_tracks,
        source_kind,
        tokens_fn,
        search_fn,
        failure_cache=failure_cache,
        match_cache=match_cache,
        cancel_check=cancel_check,
        shadow_runner=shadow_runner,
        authority=authority,
    )
    if cancelled:
        _write_not_found(not_found_records, target_name or source_label)
        return {
            "total": len(source_tracks),
            "matched": 0,
            "not_found": len(not_found_records),
        }

    new_ids = [vid for vid in matched_ids if vid not in existing_ids]
    if not new_ids:
        log.info("All matched tracks already exist in the destination.")
        _write_not_found(not_found_records, target_name or source_label)
        return {"total": 0, "matched": 0, "not_found": len(not_found_records)}

    log.info("Adding %d tracks to destination playlist...", len(new_ids))
    added, add_not_found, failed_ids = await _add_phase(
        yt_session, dest_id, new_ids, cancel_check
    )
    if failed_ids:
        for vid in failed_ids:
            not_found_records.append(
                {"source_id": vid, "source_artists": ["Unknown Artist"], "source_title": vid}
            )
    _write_not_found(not_found_records, target_name or source_label)
    return {
        "total": len(new_ids),
        "matched": added,
        "not_found": len(not_found_records),
    }


def sync_to_ytmusic_wrapper(
    source_kind: str,
    source_session,
    yt_session,
    source_ref: str,
    target_name: str | None,
    *,
    failure_cache: MatchFailureDatabase | None = None,
    match_cache: TrackMatchCache | None = None,
    cancel_check: Callable[[], bool] | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    return asyncio.run(
        sync_to_ytmusic(
            source_kind,
            source_session,
            yt_session,
            source_ref,
            target_name,
            failure_cache=failure_cache,
            match_cache=match_cache,
            cancel_check=cancel_check,
            shadow_runner=shadow_runner,
            authority=authority,
        )
    )
