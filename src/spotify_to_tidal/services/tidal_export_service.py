"""Tidal favorites → Tidal playlist (single account)."""

from __future__ import annotations

import asyncio
import logging

import tidalapi

from ..providers.tidal import (
    add_multiple_tracks_to_playlist,
    get_all_favorites,
    get_all_playlists,
    get_all_playlist_tracks,
)

__all__ = [
    "tidal_favorites_to_playlist",
    "tidal_favorites_to_playlist_wrapper",
]

log = logging.getLogger(__name__)


async def tidal_favorites_to_playlist(
    tidal_session: tidalapi.Session, playlist_name: str
) -> None:
    """Copy every Tidal favorite into a shareable playlist (creates or updates it)."""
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
        return

    log.info("Adding %d new tracks to '%s'", len(new_ids), playlist_name)
    await asyncio.to_thread(add_multiple_tracks_to_playlist, existing, new_ids)
    log.info(
        "Done! Playlist '%s' now has %d tracks",
        playlist_name,
        len(existing_track_ids) + len(new_ids),
    )
    log.info("You can now share it with your friend from the Tidal app.")


def tidal_favorites_to_playlist_wrapper(
    tidal_session: tidalapi.Session, playlist_name: str
) -> None:
    asyncio.run(tidal_favorites_to_playlist(tidal_session, playlist_name))
