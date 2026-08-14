"""Shared "write to a Tidal destination" helpers.

Every route ends with the same job: make sure a destination playlist
exists, learn which tracks it already has, add only the missing ones,
and (Spotify route) remove the dropped ones. The legacy services each
re-implemented this with subtle variants; this module is the single
implementation.

All functions are async (the paged provider helpers are async); the
blocking ``tidalapi`` calls run on the thread pool.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Callable

import tidalapi
from tqdm import tqdm

from ...infrastructure.retry import repeat_on_request_error
from .patches import (
    add_multiple_tracks_to_playlist,
    clear_tidal_playlist,
    remove_tracks_from_playlist,
)
from .playlists import get_all_playlist_tracks, get_all_playlists

if TYPE_CHECKING:
    from ...infrastructure.adaptive_request_governor import AdaptiveRequestGovernor
    from ...infrastructure.rate_limiter import AsyncRateLimiter

__all__ = [
    "find_or_create_playlist",
    "playlist_track_ids",
    "compute_missing_ids",
    "add_missing_playlist_tracks",
    "apply_diff_rewrite",
    "add_tracks_to_favorites",
]

log = logging.getLogger(__name__)


async def find_or_create_playlist(
    tidal_session: tidalapi.Session,
    playlist_name: str,
    description: str | None = None,
    *,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> tuple[tidalapi.UserPlaylist, set[int]]:
    """Find the playlist named ``playlist_name`` or create it.

    Returns ``(playlist, existing_track_ids)``; the id set is empty for
    a freshly created playlist.

    Listing strategy: with a ``request_governor`` (YT route) the listing
    is routed through it (legacy behaviour); without one the fully-paged
    helper is used (copy/export behaviour).
    """
    if request_governor is None:
        playlists = await get_all_playlists(tidal_session.user)
    else:
        playlists = await asyncio.to_thread(
            request_governor.call, tidal_session.user.playlists
        )
    existing = next((p for p in playlists if p.name == playlist_name), None)
    if existing is not None:
        existing_ids = await playlist_track_ids(
            existing, request_governor=request_governor
        )
        return existing, existing_ids
    if request_governor is None:
        playlist = await asyncio.to_thread(
            tidal_session.user.create_playlist, playlist_name, description
        )
    else:
        playlist = await asyncio.to_thread(
            request_governor.call,
            tidal_session.user.create_playlist,
            playlist_name,
            description,
        )
    return playlist, set()


async def playlist_track_ids(
    playlist: tidalapi.Playlist,
    *,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> set[int]:
    """Return the ids already present in ``playlist``."""
    if request_governor is None:
        tracks = await get_all_playlist_tracks(playlist)
    else:
        tracks = await asyncio.to_thread(request_governor.call, playlist.tracks)
    return {t.id for t in tracks}


def compute_missing_ids(candidate_ids: list[int], existing_ids: set[int]) -> list[int]:
    """Dedupe: return ``candidate_ids`` in order, minus the existing ones."""
    return [tid for tid in candidate_ids if tid not in existing_ids]


async def add_missing_playlist_tracks(
    playlist: tidalapi.UserPlaylist,
    candidate_ids: list[int],
    existing_ids: set[int],
    *,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, int, int], None] | None = None,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> tuple[int, int, bool, list[int]]:
    """Add the candidate ids not already in the destination playlist.

    Returns ``(matched, not_found, cancelled, failed_ids)`` — the same
    contract as :func:`add_multiple_tracks_to_playlist`, with the dedupe
    applied first. The add is all-or-nothing per chunk: partial refusals
    are reported through ``failed_ids``.
    """
    missing = compute_missing_ids(candidate_ids, existing_ids)
    if not missing:
        return 0, 0, False, []
    return await asyncio.to_thread(
        add_multiple_tracks_to_playlist,
        playlist,
        missing,
        cancel_check=cancel_check,
        progress_cb=progress_cb,
        request_governor=request_governor,
    )


async def apply_diff_rewrite(
    playlist: tidalapi.UserPlaylist,
    old_track_ids: list[int],
    new_track_ids: list[int],
) -> None:
    """Non-destructive playlist rewrite: add the new ids, remove the dropped.

    Reorder-only changes clear+rewrite (Tidal exposes no reordering API) —
    the single remaining destructive path, which loses no content.
    """
    old_set = set(old_track_ids)
    new_set = set(new_track_ids)

    if old_set == new_set:
        if old_track_ids == new_track_ids:
            log.info("No changes to write to Tidal playlist")
        else:
            # Reorder-only change: clear+rewrite is the only way to match
            # the new order; it is the single remaining destructive path
            # and loses no content.
            log.info("Playlist reordered; rewriting to match the new order")
            await asyncio.to_thread(clear_tidal_playlist, playlist)
            await asyncio.to_thread(
                add_multiple_tracks_to_playlist, playlist, new_track_ids
            )
        return

    to_add = [tid for tid in new_track_ids if tid not in old_set]
    to_remove = [
        i for i, tid in enumerate(old_track_ids) if tid not in new_set
    ]
    if to_remove:
        await asyncio.to_thread(remove_tracks_from_playlist, playlist, to_remove)
    if to_add:
        await asyncio.to_thread(add_multiple_tracks_to_playlist, playlist, to_add)
    if not to_add and not to_remove:
        log.info("No changes to write to Tidal playlist")


async def add_tracks_to_favorites(
    tidal_session: tidalapi.Session,
    tidal_ids: list[int],
    *,
    limiter: "AsyncRateLimiter | None" = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, int, int], None] | None = None,
) -> tuple[list[int], list[int], bool]:
    """Add ``tidal_ids`` to the account's Tidal favorites, one by one.

    Per-track with retry — a batch refusal would lose the rest. Returns
    ``(added_ids, failed_ids, cancelled)``; ``failed_ids`` are the tracks
    that exhausted their retries (they are not yet in the favorites, so a
    later run will retry them). ``limiter`` throttles when the caller
    already owns one (Spotify route); the Tidal-to-Tidal copy route relies
    on its own pacing and passes None.
    """
    added: list[int] = []
    failed: list[int] = []
    cancelled = False
    for idx, tidal_id in enumerate(
        tqdm(tidal_ids, desc="Adding new tracks to Tidal favorites")
    ):
        if cancel_check is not None and idx % 50 == 0 and cancel_check():
            cancelled = True
            break
        try:
            if limiter is not None:
                await limiter.acquire()
            await repeat_on_request_error(
                asyncio.to_thread, tidal_session.user.favorites.add_track, tidal_id
            )
            added.append(tidal_id)
        except Exception as e:  # noqa: BLE001
            # Retries exhausted: report and continue; the next run will
            # retry it (not yet in Tidal favorites).
            log.error(
                "Could not add track %s to Tidal favorites after retries: %s",
                tidal_id,
                e,
            )
            failed.append(tidal_id)
        if progress_cb is not None and (
            (idx + 1) % 10 == 0 or idx + 1 == len(tidal_ids)
        ):
            progress_cb(len(added), len(tidal_ids), len(failed))
    return added, failed, cancelled
