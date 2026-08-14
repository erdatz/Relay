"""Patches around quirks of ``tidalapi`` (etag races, silent skips, etc.)."""

from __future__ import annotations

import sys
import time
from typing import TYPE_CHECKING, List

import tidalapi
from requests import RequestException
from tidalapi.exceptions import TooManyRequests
from tqdm import tqdm

if TYPE_CHECKING:
    from ...infrastructure.adaptive_request_governor import AdaptiveRequestGovernor

__all__ = [
    "remove_indices_from_playlist",
    "safe_reparse",
    "clear_tidal_playlist",
    "remove_tracks_from_playlist",
    "add_multiple_tracks_to_playlist",
]


def remove_indices_from_playlist(
    playlist: tidalapi.UserPlaylist, indices: List[int]
) -> None:
    """DELETE the given indices in a single Tidal API call (uses ``If-None-Match``)."""
    headers = {"If-None-Match": playlist._etag}
    index_string = ",".join(map(str, indices))
    playlist.request.request(
        "DELETE",
        (playlist._base_url + "/items/%s") % (playlist.id, index_string),
        headers=headers,
    )


def _tidal_call(request_governor, function, *args, **kwargs):
    if request_governor is not None:
        return request_governor.call(function, *args, **kwargs)
    return function(*args, **kwargs)


def safe_reparse(
    playlist: tidalapi.UserPlaylist,
    retries: int = 5,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> bool:
    """Try to reparse the playlist with exponential backoff. Returns success."""
    attempts = 1 if request_governor is not None else retries
    for attempt in range(attempts):
        try:
            _tidal_call(request_governor, playlist._reparse)
            return True
        except (TooManyRequests, RequestException):
            if request_governor is not None:
                raise
            time.sleep(2 ** attempt)
        except Exception:  # noqa: BLE001
            time.sleep(2 ** attempt)
    return False


def clear_tidal_playlist(
    playlist: tidalapi.UserPlaylist, chunk_size: int = 20
) -> None:
    """Wipe every track from a Tidal playlist (used before a full rewrite)."""
    if not safe_reparse(playlist):
        print(
            "Warning: could not reparse Tidal playlist before clearing, "
            "skipping clear.",
            file=sys.stderr,
        )
        return

    total = playlist.num_tracks
    stale_rounds = 0
    with tqdm(desc="Erasing existing tracks from Tidal playlist", total=total) as progress:
        while playlist.num_tracks > 0:
            before = playlist.num_tracks
            indices = list(range(min(playlist.num_tracks, chunk_size)))
            for _attempt in range(3):
                try:
                    remove_indices_from_playlist(playlist, indices)
                    break
                except Exception:  # noqa: BLE001
                    chunk_size = max(1, chunk_size // 2)
                    indices = list(range(min(playlist.num_tracks, chunk_size)))
                    time.sleep(1)
            if not safe_reparse(playlist):
                print(
                    "Warning: could not reparse playlist after deletion, "
                    "aborting clear.",
                    file=sys.stderr,
                )
                break
            progress.update(len(indices))
            if playlist.num_tracks < before:
                stale_rounds = 0
            else:
                stale_rounds += 1
                if stale_rounds >= 3:
                    print(
                        "Warning: Tidal playlist did not shrink after 3 "
                        "attempts, aborting clear to avoid an infinite loop.",
                        file=sys.stderr,
                    )
                    break


def remove_tracks_from_playlist(
    playlist: tidalapi.UserPlaylist,
    indices: List[int],
    chunk_size: int = 20,
) -> None:
    """Remove tracks by index with retry, without clearing the playlist.

    Indices are processed in DESCENDING order (highest first) so earlier
    indices stay valid after each DELETE — Tidal compacts the list after
    every removal. This is the non-destructive alternative to
    ``clear_tidal_playlist`` for the diff-based playlist rewrite: dropped
    tracks are removed in place and everything else survives.
    """
    if not indices:
        return
    # Orden descendente GLOBAL y luego chunks: tras eliminar los índices
    # altos, los bajos siguen siendo válidos (Tidal compacta la lista).
    ordered = sorted(indices, reverse=True)
    for offset in range(0, len(ordered), chunk_size):
        chunk = ordered[offset : offset + chunk_size]
        for _attempt in range(3):
            try:
                remove_indices_from_playlist(playlist, chunk)
                break
            except Exception:  # noqa: BLE001
                time.sleep(1)
        else:
            raise RuntimeError(
                f"Could not remove {len(chunk)} tracks from the Tidal playlist "
                "after retries"
            )
        if not safe_reparse(playlist):
            raise RuntimeError(
                "Could not reparse the Tidal playlist after removing tracks"
            )


def add_multiple_tracks_to_playlist(
    playlist: tidalapi.UserPlaylist,
    track_ids: List[int],
    chunk_size: int = 20,
    cancel_check=None,
    progress_cb=None,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> tuple[int, int, bool, List[int]]:
    """Add ``track_ids`` in chunks, retrying silently-skipped tracks one by one.

    When ``cancel_check`` is provided it is consulted at every chunk
    boundary (≤ 50 tracks); returning True stops the copy early. Returns
    ``(matched, not_found, cancelled)`` so callers can report partial
    results (design D3) and tell the user WHICH tracks could not
    be copied (not just how many).

    ``progress_cb`` (optional) is called after every chunk with
    ``(matched, total, not_found)`` so callers can stream live progress
    (the ``PROGRESS`` contract consumed by the desktop app).
    """
    matched = 0
    not_found = 0
    total = len(track_ids)
    failed_ids: List[int] = []
    for offset in tqdm(
        range(0, len(track_ids), chunk_size),
        desc="Adding new tracks to Tidal playlist",
    ):
        if cancel_check is not None and cancel_check():
            return matched, not_found, True, failed_ids
        chunk = track_ids[offset : offset + chunk_size]
        safe_reparse(playlist, request_governor=request_governor)
        added: list = []
        # Keep two functional attempts for Tidal's silent ``[]`` refusal.
        # Governed exceptions are re-raised below because the governor already
        # exhausted its own retry policy.
        attempts = 2
        for _attempt in range(attempts):
            try:
                added = _tidal_call(request_governor, playlist.add, chunk)
                break
            except (TooManyRequests, RequestException):
                if request_governor is not None:
                    raise
                time.sleep(1)
            except Exception:  # noqa: BLE001
                time.sleep(1)
        if len(added) < len(chunk):
            added_set = set(added)
            for track_id in chunk:
                if track_id in added_set:
                    matched += 1
                    continue
                safe_reparse(playlist, request_governor=request_governor)
                for _attempt in range(attempts):
                    try:
                        added_single = _tidal_call(
                            request_governor, playlist.add, [track_id]
                        )
                        if added_single:
                            matched += 1
                            break
                    except (TooManyRequests, RequestException):
                        if request_governor is not None:
                            raise
                        time.sleep(1)
                    except Exception:  # noqa: BLE001
                        time.sleep(1)
                else:
                    print(
                        f"Skipping track that Tidal refused to add: {track_id}",
                        file=sys.stderr,
                    )
                    not_found += 1
                    failed_ids.append(track_id)
        else:
            matched += len(added)
        if progress_cb is not None:
            progress_cb(matched, total, not_found)
    return matched, not_found, False, failed_ids
