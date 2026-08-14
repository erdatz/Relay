"""Tidal favorites → Tidal playlist (single account)."""

from __future__ import annotations

import asyncio
import logging

from ..domain.models import SyncResult
from ..providers.tidal import (
    add_multiple_tracks_to_playlist,
    get_all_favorites,
    get_all_playlists,
    get_all_playlist_tracks,
)
from .protocols import TidalSession

__all__ = [
    "tidal_favorites_to_playlist",
    "tidal_favorites_to_playlist_wrapper",
]

log = logging.getLogger(__name__)


async def tidal_favorites_to_playlist(
    tidal_session: TidalSession, playlist_name: str
) -> SyncResult:
    """Copy every Tidal favorite into a shareable playlist (creates or updates it).

    Returns a ``{"total", "matched", "not_found"}`` stats dict so the
    CLI can render the SUMMARY contract (REQ-004): ``total`` is the
    number of favorites and ``matched`` the ones present in the playlist
    after the run (newly added + already there). ``not_found`` is
    structurally always 0: ``add_multiple_tracks_to_playlist`` is
    all-or-nothing per call and raises on failure, so a partial export
    surfaces as a SUMMARY error instead of a per-track count.
    """
    log.info("Loading your Tidal favorites...")
    all_favorites = await get_all_favorites(tidal_session.user.favorites, order="DATE")
    log.info("Found %d favorite tracks", len(all_favorites))

    tidal_playlists = await get_all_playlists(tidal_session.user)
    existing = next((p for p in tidal_playlists if p.name == playlist_name), None)

    if existing:
        log.info("Playlist '%s' already exists — updating it", playlist_name)
        existing_track_ids = [t.id for t in await get_all_playlist_tracks(existing)]
    else:
        log.info("Creating new playlist '%s'", playlist_name)
        existing = await asyncio.to_thread(
            tidal_session.user.create_playlist,
            playlist_name,
            "My Tidal favorites — exported playlist",
        )
        existing_track_ids = []

    existing_id_set = set(existing_track_ids)
    new_ids = [t.id for t in all_favorites if t.id not in existing_id_set]

    if not new_ids:
        log.info("No new tracks to add — playlist is already up to date.")
        return {
            "total": len(all_favorites),
            "matched": len(existing_id_set),
            "not_found": 0,
        }

    log.info("Adding %d new tracks to '%s'", len(new_ids), playlist_name)
    await asyncio.to_thread(add_multiple_tracks_to_playlist, existing, new_ids)
    log.info(
        "Done! Playlist '%s' now has %d tracks",
        playlist_name,
        len(existing_track_ids) + len(new_ids),
    )
    log.info("You can now share it with your friend from the Tidal app.")
    return {
        "total": len(all_favorites),
        "matched": len(existing_id_set) + len(new_ids),
        "not_found": 0,
    }


def tidal_favorites_to_playlist_wrapper(
    tidal_session: TidalSession, playlist_name: str
) -> SyncResult:
    return asyncio.run(tidal_favorites_to_playlist(tidal_session, playlist_name))
