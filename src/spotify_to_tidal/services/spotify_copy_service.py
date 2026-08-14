"""Spotify → Spotify copies (between two accounts).

Two flavours are supported:

* favorites (``Liked Songs`` sentinel) → a playlist on the target account,
* any playlist by id → a playlist on the target account.

The destination is either an existing playlist (``target_mode="existing"``
with ``target_id``) or a playlist resolved by name — reused when the
target account already owns one with that name, created otherwise
(``target_mode="new"``, the default).

This mirrors the Tidal → Tidal copy service: same stats contract
(``matched/total/not_found/cancelled/skipped/source_total/failed``),
same progress cadence, same not-found export convention.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING

from ..domain.exports import write_not_found_txt
from ..domain.models import FailedTrackDetail, SyncResult
from ..infrastructure.retry import repeat_on_request_error
from ..providers.spotify import fetch_favorite_tracks, fetch_playlist_tracks, fetch_user_playlists
from ..providers.spotify.destination import (
    ADD_TRACKS_CHUNK,
    add_tracks_to_playlist,
    create_playlist,
    playlist_track_ids,
)
from .pipeline import BatchCancelled, run_governed_batch
from .tidal_destination import emit_progress

if TYPE_CHECKING:
    import spotipy

__all__ = [
    "SPOTIFY_LIKED_SENTINEL",
    "copy_spotify_playlist_between_accounts",
    "copy_spotify_playlist_between_accounts_wrapper",
]

log = logging.getLogger(__name__)


# String used to mean "the favorites pseudo-playlist" on the Spotify side.
SPOTIFY_LIKED_SENTINEL = "Liked Songs"


def _track_details(source_tracks: list[dict], failed_ids: list[str]) -> list[FailedTrackDetail]:
    """Map Spotify track ids back to ``{"id", "name", "artist"}``."""
    by_id = {t.get("id"): t for t in source_tracks}
    details: list[FailedTrackDetail] = []
    for tid in failed_ids:
        track = by_id.get(tid)
        if track is None:
            details.append({"id": tid, "name": None, "artist": None})
            continue
        artists = ", ".join(a.get("name", "") for a in (track.get("artists") or []) if a.get("name"))
        details.append({"id": tid, "name": track.get("name"), "artist": artists or "Unknown Artist"})
    return details


def _report_failed_tracks(failed: list[FailedTrackDetail], destination_label: str) -> None:
    """Surface failed tracks: a console line and the not-found TXT export."""
    if not failed:
        return
    labels = [
        f"{(e.get('name') or 'Unknown Track')} - {(e.get('artist') or 'Unknown Artist')}"
        for e in failed
    ]
    print(
        f"Could not copy {len(failed)} tracks: " + ", ".join(labels),
        file=sys.stderr,
        flush=True,
    )
    write_not_found_txt(
        [
            {
                "source_id": str(entry["id"]),
                "source_artists": [entry.get("artist") or "Unknown Artist"],
                "source_title": entry.get("name") or "Unknown Track",
            }
            for entry in failed
        ],
        destination_label,
        output_dir=".",
    )


async def _load_source_tracks(source_spotify, source_ref: str) -> tuple[list[dict], str]:
    """Load the source tracks (favorites sentinel or playlist by id)."""
    if source_ref == SPOTIFY_LIKED_SENTINEL:
        log.info("Loading liked songs from source Spotify account...")
        tracks = await fetch_favorite_tracks(source_spotify)
        label = SPOTIFY_LIKED_SENTINEL
    else:
        log.info("Loading tracks from source Spotify playlist '%s'...", source_ref)
        tracks = await fetch_playlist_tracks(
            source_spotify, {"id": source_ref, "name": source_ref}
        )
        label = source_ref
    log.info("Found %d tracks in source", len(tracks))
    return tracks, label


async def _resolve_target_playlist(
    target_spotify, target_mode: str, target_name: str | None, target_id: str | None
) -> str:
    """Resolve the destination playlist id (existing by id, or by name)."""
    if target_mode == "existing":
        if not target_id:
            raise ValueError("target_mode='existing' requires a target_id")
        return target_id
    if not target_name or not target_name.strip():
        raise ValueError("Falta el nombre de la playlist destino")
    name = target_name.strip()
    playlists = await fetch_user_playlists(target_spotify)
    for playlist in playlists:
        if (playlist.get("name") or "").strip().casefold() == name.casefold():
            return playlist["id"]
    created = await asyncio.to_thread(
        create_playlist, target_spotify, name, "Imported from another Spotify account"
    )
    return created["id"]


async def _add_chunks(
    target_spotify, dest_id: str, new_ids: list[str], cancel_check: Callable[[], bool] | None
) -> tuple[int, int, bool, list[str]]:
    """Add ids in API-sized chunks under the governor; returns
    ``(matched, not_found, cancelled, failed_ids)``."""
    chunks = [
        new_ids[start : start + ADD_TRACKS_CHUNK]
        for start in range(0, len(new_ids), ADD_TRACKS_CHUNK)
    ]
    state = {"matched": 0, "not_found": 0}
    failed_tids: list[str] = []

    async def _add_chunk(chunk: list[str], limiter) -> None:
        await repeat_on_request_error(
            lambda: asyncio.to_thread(add_tracks_to_playlist, target_spotify, dest_id, chunk)
        )

    def _on_result(idx: int, result, done: int) -> None:
        chunk = chunks[idx]
        if isinstance(result, BatchCancelled):
            return
        if isinstance(result, BaseException):
            failed_tids.extend(chunk)
            state["not_found"] += len(chunk)
        else:
            state["matched"] += len(chunk)
        if done % 5 == 0 or done == len(chunks):
            emit_progress(state["matched"], len(new_ids), state["not_found"])

    results = await run_governed_batch(
        chunks,
        _add_chunk,
        max_concurrency=1,
        rate_limit=None,
        on_result=_on_result,
        cancel_check=cancel_check,
    )
    cancelled = any(isinstance(r, BatchCancelled) for r in results)
    return state["matched"], state["not_found"], cancelled, failed_tids


async def copy_spotify_playlist_between_accounts(
    source_spotify,
    target_spotify,
    source_ref: str,
    *,
    target_mode: str = "new",
    target_name: str | None = None,
    target_id: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> SyncResult:
    """Copy favorites (or a playlist by id) between two Spotify accounts.

    Returns the same stats contract as the Tidal → Tidal copy service:
    ``matched``/``total``/``not_found``/``cancelled``/``skipped``/
    ``source_total``/``failed``.
    """
    source_tracks, source_label = await _load_source_tracks(source_spotify, source_ref)
    source_ids = [t.get("id") for t in source_tracks if t.get("id")]
    source_total = len(source_ids)
    if not source_ids:
        log.info("Source has no tracks; nothing to copy.")
        return {
            "matched": 0,
            "total": 0,
            "not_found": 0,
            "cancelled": False,
            "skipped": 0,
            "source_total": 0,
            "failed": [],
        }

    dest_id = await _resolve_target_playlist(
        target_spotify, target_mode, target_name, target_id
    )
    existing_ids = await asyncio.to_thread(playlist_track_ids, target_spotify, dest_id)

    new_ids = [tid for tid in source_ids if tid not in existing_ids]
    skipped = len(source_ids) - len(new_ids)
    if skipped:
        print(
            f"{skipped} tracks already exist in the destination and were skipped",
            file=sys.stderr,
            flush=True,
        )
    if not new_ids:
        log.info("No new tracks to copy.")
        return {
            "matched": 0,
            "total": 0,
            "not_found": 0,
            "cancelled": False,
            "skipped": skipped,
            "source_total": source_total,
            "failed": [],
        }

    log.info("Copying %d tracks to target playlist...", len(new_ids))
    matched, not_found, cancelled, failed_tids = await _add_chunks(
        target_spotify, dest_id, new_ids, cancel_check
    )
    failed = _track_details(source_tracks, failed_tids)
    _report_failed_tracks(failed, target_name or source_label)
    log.info("Done copying playlist between accounts.")
    return {
        "matched": matched,
        "total": len(new_ids),
        "not_found": not_found,
        "cancelled": cancelled,
        "skipped": skipped,
        "source_total": source_total,
        "failed": failed,
    }


def copy_spotify_playlist_between_accounts_wrapper(
    source_spotify,
    target_spotify,
    source_ref: str,
    *,
    target_mode: str = "new",
    target_name: str | None = None,
    target_id: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> SyncResult:
    return asyncio.run(
        copy_spotify_playlist_between_accounts(
            source_spotify,
            target_spotify,
            source_ref,
            target_mode=target_mode,
            target_name=target_name,
            target_id=target_id,
            cancel_check=cancel_check,
        )
    )
