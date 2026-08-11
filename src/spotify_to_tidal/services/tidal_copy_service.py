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
import sys
from collections.abc import Callable

import tidalapi
from tqdm import tqdm

from ..domain.exports import write_not_found_txt
from ..infrastructure.retry import repeat_on_request_error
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
    "normalize_playlist_name",
]

log = logging.getLogger(__name__)


# String used to mean "the favorites pseudo-playlist"
FAVORITES_SENTINEL = "Favorites / Tracks"

# Tidal's default personal playlist is shown under a localized name that
# means exactly the favorites pseudo-playlist ("My Collection" / "Mi
# colección"). Normalized to the sentinel so both ends of the copy agree.
_MY_COLLECTION_ALIASES = frozenset({"my collection", "mi colección"})


def normalize_playlist_name(name: str | None) -> str | None:
    """Map a Tidal playlist label onto the canonical name the copy service
    understands.

    ``None``/empty input stays ``None``; whitespace is trimmed; Tidal's
    default personal playlist label ("My Collection" / "Mi colección",
    case-insensitive) becomes :data:`FAVORITES_SENTINEL`. Any other name
    is returned stripped.
    """
    if not name:
        return None
    stripped = name.strip()
    if not stripped:
        return None
    if stripped.casefold() in _MY_COLLECTION_ALIASES:
        return FAVORITES_SENTINEL
    return stripped


def _emit_progress(matched: int, total: int, not_found: int) -> None:
    """Stream one ``PROGRESS <matched> <total> <not_found>`` line to stderr.

    The desktop app (Electron) consumes these lines to render live progress;
    stderr + flush keeps them flowing even when stdout is block-buffered.
    """
    # El \r inicial pisa la barra tqdm que puede estar a mitad de linea en
    # el mismo flujo (tqdm no termina con \n): asi la linea PROGRESS queda
    # limpia para el parser de la app (el pump de Electron toma el tail
    # posterior al ultimo \r) y no se fusiona con la barra.
    print(f"\rPROGRESS {matched} {total} {not_found}", file=sys.stderr, flush=True)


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
def _track_details(source_tracks: list, track_ids: list) -> list[dict]:
    """Map Tidal track ids back to ``{"id", "name", "artist"}`` so the
    results screen can show WHICH tracks failed, not just a count.
    """
    by_id = {t.id: t for t in source_tracks}
    details = []
    for tid in track_ids:
        track = by_id.get(tid)
        if track is None:
            details.append({"id": tid, "name": None, "artist": None})
            continue
        artists = (
            ", ".join(a.name for a in track.artists)
            if track.artists
            else "Unknown Artist"
        )
        details.append({"id": track.id, "name": track.name, "artist": artists})
    return details


def _report_failed_tracks(failed: list[dict], destination_label: str) -> None:
    """Surface failed tracks: a console line (visible in the desktop app log)
    and a ``songs not found - <name> <ts>.txt`` file matching the st/yt
    export convention (``<id>: <artists> - <title>`` per line).
    """
    if not failed:
        return
    labels = []
    for entry in failed:
        name = entry.get("name") or "Unknown Track"
        artist = entry.get("artist") or "Unknown Artist"
        labels.append(f"{name} - {artist}")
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


async def copy_tidal_playlist_between_accounts(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    source_playlist_name: str,
    target_playlist_name: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict:
    """Copy a playlist (or the favorites sentinel) between two accounts.

    ``cancel_check`` is consulted at chunk boundaries (playlist path) and
    every 50 tracks (favorites path); returning True stops the copy early.
    Returns ``{"matched", "total", "not_found", "cancelled", "skipped",
    "source_total", "failed"}`` so the CLI can render the SUMMARY contract
    (REQ-004). ``skipped`` counts source tracks already present in the
    destination (they are not copied again); ``source_total`` is the size of
    the source (``skipped + total``); ``failed`` is a list of
    ``{"id", "name", "artist"}`` for the tracks the destination refused.
    """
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
        skipped = len(source_ids) - len(new_ids)
        source_by_id = {t.id: t for t in source_tracks}
        failed_tids: list = []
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
                "source_total": len(source_ids),
                "failed": [],
            }
        log.info("Copying %d tracks to target favorites...", len(new_ids))
        matched = 0
        not_found = 0
        cancelled = False
        for idx, tid in enumerate(
            tqdm(new_ids, desc="Adding new tracks to target favorites")
        ):
            if cancel_check is not None and idx % 50 == 0 and cancel_check():
                cancelled = True
                break
            try:
                await repeat_on_request_error(
                    asyncio.to_thread,
                    target_session.user.favorites.add_track,
                    tid,
                )
                matched += 1
            except Exception as e:  # noqa: BLE001
                # Retries exhausted: only now count it as not found.
                failed_tids.append(tid)
                track = source_by_id.get(tid)
                if track is not None:
                    artists = (
                        ", ".join(a.name for a in track.artists)
                        if track.artists
                        else "Unknown Artist"
                    )
                    label = f"{track.name} - {artists}"
                else:
                    label = str(tid)
                log.warning("Track %s (%s) not added after retries: %s", tid, label, e)
                not_found += 1
            if (idx + 1) % 10 == 0 or idx + 1 == len(new_ids):
                _emit_progress(matched, len(new_ids), not_found)
        _report_failed_tracks(_track_details(source_tracks, failed_tids), destination_name)
        log.info("Done copying tracks to target favorites.")
        return {
            "matched": matched,
            "total": len(new_ids),
            "not_found": not_found,
            "cancelled": cancelled,
            "skipped": skipped,
            "source_total": len(source_ids),
            "failed": _track_details(source_tracks, failed_tids),
        }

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
            "source_total": len(source_ids),
            "failed": [],
        }

    log.info("Copying %d tracks to target playlist...", len(new_ids))
    matched, not_found, cancelled, failed_tids = await asyncio.to_thread(
        add_multiple_tracks_to_playlist,
        target_playlist,
        new_ids,
        cancel_check=cancel_check,
        progress_cb=_emit_progress,
    )
    _report_failed_tracks(_track_details(source_tracks, failed_tids), destination_name)
    log.info("Done copying playlist between accounts.")
    return {
        "matched": matched,
        "total": len(new_ids),
        "not_found": not_found,
        "cancelled": cancelled,
        "skipped": skipped,
        "source_total": len(source_ids),
        "failed": _track_details(source_tracks, failed_tids),
    }


def copy_tidal_playlist_between_accounts_wrapper(
    source_session: tidalapi.Session,
    target_session: tidalapi.Session,
    source_playlist_name: str,
    target_playlist_name: str | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> dict:
    return asyncio.run(
        copy_tidal_playlist_between_accounts(
            source_session,
            target_session,
            source_playlist_name,
            target_playlist_name,
            cancel_check,
        )
    )
