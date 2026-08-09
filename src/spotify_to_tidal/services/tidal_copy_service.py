"""Tidal → Tidal copies (between two accounts).

Three flavours are supported:

* :func:`copy_tidal_favorites_between_accounts` — copy the source
  account's favorites into a playlist on the target account.
* :func:`copy_tidal_playlist_between_accounts` — copy any playlist
  (or the favorites pseudo-playlist) from source to target, optionally
  renaming it.
"""

from __future__ import annotations

import asyncio
import logging

import tidalapi
from tqdm import tqdm

from ..providers.tidal import (
    add_multiple_tracks_to_playlist,
    get_all_favorites,
    get_all_playlists,
    get_all_playlist_tracks,
)

__all__ = [
    "FAVORITES_SENTINEL",
    "copy_tidal_favorites_between_accounts",
    "copy_tidal_favorites_between_accounts_wrapper",
    "copy_tidal_playlist_between_accounts",
    "copy_tidal_playlist_between_accounts_wrapper",
]

log = logging.getLogger(__name__)


# String used to mean "the favorites pseudo-playlist"
FAVORITES_SENTINEL = "Favorites / Tracks"


# ---------------------------------------------------------------------------
# Favorites → playlist on another account
# ---------------------------------------------------------------------------
async def copy_tidal_favorites_between_accounts(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    playlist_name: str,
) -> None:
    log.info("Loading favorites from source Tidal account...")
    source_favorites = await get_all_favorites(
        source_session.user.favorites, order="DATE"
    )
    source_ids = [t.id for t in source_favorites]
    log.info("Found %d favorite tracks in source account", len(source_ids))

    target_playlists = await get_all_playlists(target_session.user)
    target_playlist = next(
        (p for p in target_playlists if p.name == playlist_name), None
    )
    if target_playlist is None:
        log.info("Creating target playlist '%s'", playlist_name)
        target_playlist = await asyncio.to_thread(
            target_session.user.create_playlist,
            playlist_name,
            "Imported from another Tidal account",
        )
        existing_ids: set[int] = set()
    else:
        log.info("Updating existing target playlist '%s'", playlist_name)
        existing_ids = {t.id for t in await get_all_playlist_tracks(target_playlist)}

    new_ids = [tid for tid in source_ids if tid not in existing_ids]
    if not new_ids:
        log.info("No new tracks to copy.")
        return

    log.info("Copying %d tracks to target playlist...", len(new_ids))
    await asyncio.to_thread(add_multiple_tracks_to_playlist, target_playlist, new_ids)
    log.info("Done copying favorites between accounts.")


def copy_tidal_favorites_between_accounts_wrapper(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    playlist_name: str,
) -> None:
    asyncio.run(
        copy_tidal_favorites_between_accounts(
            source_session, target_session, playlist_name
        )
    )


# ---------------------------------------------------------------------------
# Any playlist → any playlist (with favorites sentinel support on both ends)
# ---------------------------------------------------------------------------
async def copy_tidal_playlist_between_accounts(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    source_playlist_name: str,
    target_playlist_name: str | None = None,
) -> None:
    if source_playlist_name == FAVORITES_SENTINEL:
        log.info("Loading favorite tracks from source Tidal account...")
        source_tracks = await get_all_favorites(
            source_session.user.favorites, order="DATE"
        )
        source_ids = [t.id for t in source_tracks]
        source_label = FAVORITES_SENTINEL
    else:
        log.info("Loading playlists from source Tidal account...")
        source_playlists = await get_all_playlists(source_session.user)
        source_playlist = next(
            (p for p in source_playlists if p.name == source_playlist_name), None
        )
        if source_playlist is None:
            raise ValueError(f"Source playlist '{source_playlist_name}' not found")
        log.info("Loading tracks from source playlist '%s'", source_playlist.name)
        source_tracks = await get_all_playlist_tracks(source_playlist)
        source_ids = [t.id for t in source_tracks]
        source_label = source_playlist.name

    destination_name = target_playlist_name or source_label

    if destination_name == FAVORITES_SENTINEL:
        log.info("Loading favorite tracks from target Tidal account...")
        existing_ids = {
            t.id
            for t in await get_all_favorites(
                target_session.user.favorites, order="DATE"
            )
        }
        new_ids = [tid for tid in source_ids if tid not in existing_ids]
        if not new_ids:
            log.info("No new tracks to copy.")
            return
        log.info("Copying %d tracks to target favorites...", len(new_ids))
        for tid in tqdm(new_ids, desc="Adding new tracks to target favorites"):
            await asyncio.to_thread(target_session.user.favorites.add_track, tid)
        log.info("Done copying tracks to target favorites.")
        return

    target_playlists = await get_all_playlists(target_session.user)
    target_playlist = next(
        (p for p in target_playlists if p.name == destination_name), None
    )
    if target_playlist is None:
        log.info("Creating target playlist '%s'", destination_name)
        target_playlist = await asyncio.to_thread(
            target_session.user.create_playlist,
            destination_name,
            f"Imported from Tidal source '{source_label}'",
        )
        existing_ids = set()
    else:
        log.info("Updating existing target playlist '%s'", destination_name)
        existing_ids = {t.id for t in await get_all_playlist_tracks(target_playlist)}

    new_ids = [tid for tid in source_ids if tid not in existing_ids]
    if not new_ids:
        log.info("No new tracks to copy.")
        return

    log.info("Copying %d tracks to target playlist...", len(new_ids))
    await asyncio.to_thread(add_multiple_tracks_to_playlist, target_playlist, new_ids)
    log.info("Done copying playlist between accounts.")


def copy_tidal_playlist_between_accounts_wrapper(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    source_playlist_name: str,
    target_playlist_name: str | None = None,
) -> None:
    asyncio.run(
        copy_tidal_playlist_between_accounts(
            source_session,
            target_session,
            source_playlist_name,
            target_playlist_name,
        )
    )
