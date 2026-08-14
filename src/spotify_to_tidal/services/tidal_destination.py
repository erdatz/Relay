"""Shared Tidal destination: find-or-create + load existing + dedupe + add-missing.

The three services (Spotify sync, YT Music sync and Tidal→Tidal copy) all
finish against the same destination steps: locate (or create) the target
playlist, load the track ids already present, filter out duplicates and add
what is missing. This module is the single implementation of that flow.

* :func:`find_or_create_playlist` — find by name or create (YT sync, Tidal copy)
* :func:`load_or_create_playlist` — use a pre-resolved playlist or create
  (Spotify sync; the CLI already resolved the destination by name)
* :func:`dedupe_ids` — drop ids already present, order preserved
* :func:`add_missing_tracks` — add the new ids in chunks (governed / cancellable)
* :func:`rewrite_playlist_contents` — diff-based non-destructive rewrite
  (the Spotify sync variant)
* :func:`emit_progress` — the single ``PROGRESS`` line implementation
  (REQ-004), previously copy-pasted in two services
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from ..infrastructure import ndjson
from ..infrastructure.adaptive_request_governor import AsyncGovernor
from ..infrastructure.rate_limiter import RequestGovernor
from ..providers.tidal import (
    add_multiple_tracks_to_playlist,
    clear_tidal_playlist,
    get_all_playlist_tracks,
    remove_tracks_from_playlist,
)
from .protocols import TidalSession

if TYPE_CHECKING:
    import tidalapi

log = logging.getLogger(__name__)

__all__ = [
    "emit_progress",
    "find_or_create_playlist",
    "load_or_create_playlist",
    "dedupe_ids",
    "add_missing_tracks",
    "rewrite_playlist_contents",
]


def emit_progress(matched: int, total: int, not_found: int) -> None:
    """Stream one NDJSON ``progress`` event to stdout (REQ-004).

    The desktop app consumes these events to render live progress; stdout
    carries the machine contract (human text goes to stderr). Flush keeps
    the events flowing even when stdout is block-buffered.
    """
    ndjson.emit(
        {
            "type": "progress",
            "matched": matched,
            "total": total,
            "not_found": not_found,
        }
    )


async def _governed_call(
    request_governor: RequestGovernor | None,
    function: Callable[..., Any],
    *args: Any,
    **kwargs: Any,
) -> Any:
    """Run a blocking Tidal call, optionally governed.

    ``request_governor`` is the async interface shared by the async rate
    limiter and the adaptive governor (wrapped in :class:`AsyncGovernor`);
    ``None`` means an ungoverned direct call. This is the single place
    where the governed/ungoverned fork lives.
    """
    if request_governor is None:
        return await asyncio.to_thread(function, *args, **kwargs)
    return await request_governor.call(function, *args, **kwargs)


async def _list_playlists(
    tidal_session: TidalSession,
    request_governor: RequestGovernor | None,
) -> list[tidalapi.Playlist]:
    """Every playlist of the user, optionally through the request governor."""
    return await _governed_call(request_governor, tidal_session.user.playlists)


async def _load_existing_tracks(
    playlist: tidalapi.Playlist,
    request_governor: RequestGovernor | None,
) -> list[tidalapi.Track]:
    """Return the track objects already present in ``playlist``.

    Without a governor the page-through helper is used (fan-out over the
    collection — the mechanism the sync services have always used); with
    one, the SDK property goes through the governor so the rate limiter
    sees every destination read.
    """
    if request_governor is None:
        return await get_all_playlist_tracks(playlist)
    return await _governed_call(request_governor, playlist.tracks)


async def _create_playlist(
    tidal_session: TidalSession,
    target_name: str,
    description: str | None,
    request_governor: RequestGovernor | None,
) -> tidalapi.Playlist:
    return await _governed_call(
        request_governor,
        tidal_session.user.create_playlist,
        target_name,
        description,
    )


async def find_or_create_playlist(
    tidal_session: TidalSession,
    target_name: str,
    description: str | None = None,
    *,
    request_governor: RequestGovernor | None = None,
    existing_playlists: Sequence[tidalapi.Playlist] | None = None,
    wrap_errors: bool = False,
) -> tuple[tidalapi.Playlist, list[tidalapi.Track]]:
    """Return ``(playlist, existing_tracks)`` for a named destination.

    Searches ``existing_playlists`` when given (the caller already listed
    them), otherwise lists ``tidal_session.user.playlists`` (governed when
    ``request_governor`` is set). Creates the playlist — with an empty
    ``existing_tracks`` — when no playlist matches ``target_name``.

    ``wrap_errors=True`` (the YT sync behaviour) converts listing/loading
    failures into clear ``RuntimeError`` messages that refuse to create a
    duplicate playlist or re-add tracks blindly.
    """
    if existing_playlists is None:
        try:
            existing_playlists = await _list_playlists(tidal_session, request_governor)
        except Exception as e:  # noqa: BLE001
            if not wrap_errors:
                raise
            raise RuntimeError(
                "Could not list Tidal playlists; refusing to create a "
                f"duplicate playlist: {e}"
            ) from e
    target = next((p for p in existing_playlists if p.name == target_name), None)
    if target is not None:
        try:
            return target, await _load_existing_tracks(target, request_governor)
        except Exception as e:  # noqa: BLE001
            if not wrap_errors:
                raise
            raise RuntimeError(
                "Could not load existing tracks from target playlist "
                f"{target.name!r}; refusing to re-add duplicates: {e}"
            ) from e
    created = await _create_playlist(
        tidal_session, target_name, description, request_governor
    )
    return created, []


async def load_or_create_playlist(
    tidal_session: TidalSession,
    target_name: str,
    description: str | None,
    pre_resolved: tidalapi.Playlist | None,
) -> tuple[tidalapi.Playlist, list[tidalapi.Track]]:
    """Return ``(playlist, existing_tracks)`` using ``pre_resolved``.

    The Spotify sync CLI already resolved the destination before the sync
    (``pick_tidal_playlist_for_spotify_playlist``); a ``None`` here means
    the playlist does not exist yet and must be created. Loading failures
    propagate as-is (the caller isolates them per playlist).
    """
    if pre_resolved is not None:
        return pre_resolved, await _load_existing_tracks(pre_resolved, None)
    created = await _create_playlist(tidal_session, target_name, description, None)
    return created, []


def dedupe_ids(track_ids: Sequence[int], existing_ids: set[int]) -> list[int]:
    """Return ``track_ids`` without the ones already in ``existing_ids``.

    Order is preserved (matters for playlist order and for the chunked add).
    """
    return [tid for tid in track_ids if tid not in existing_ids]


def _sync_governor(request_governor: RequestGovernor | None) -> Any:
    """Unwrap an :class:`AsyncGovernor` back to its sync instance.

    The provider write helpers take the sync :class:`AdaptiveRequestGovernor`
    (they run in a worker thread); adapters wrapping it are unwrapped here
    so the original instance reaches the provider unchanged.
    """
    if isinstance(request_governor, AsyncGovernor):
        return request_governor.governor
    return request_governor


async def add_missing_tracks(
    playlist: tidalapi.Playlist,
    new_ids: Sequence[int],
    *,
    request_governor: RequestGovernor | None = None,
    cancel_check: Callable[[], bool] | None = None,
    progress_cb: Callable[[int, int, int], None] | None = None,
) -> tuple[int, int, bool, list[int]]:
    """Add ``new_ids`` to ``playlist`` in chunks.

    Returns ``(matched, not_found, cancelled, failed_ids)`` from the
    provider loop; ``(0, 0, False, [])`` when there is nothing to add.
    """
    if not new_ids:
        return 0, 0, False, []
    kwargs: dict = {}
    if cancel_check is not None:
        kwargs["cancel_check"] = cancel_check
    if progress_cb is not None:
        kwargs["progress_cb"] = progress_cb
    if request_governor is not None:
        kwargs["request_governor"] = _sync_governor(request_governor)
    return await asyncio.to_thread(
        add_multiple_tracks_to_playlist, playlist, list(new_ids), **kwargs
    )


async def rewrite_playlist_contents(
    playlist: tidalapi.Playlist,
    old_tidal_track_ids: Sequence[int],
    new_tidal_track_ids: Sequence[int],
) -> None:
    """Diff-based non-destructive rewrite of a playlist's contents.

    Same content is a no-op; a pure reorder is the single remaining
    destructive path (Tidal exposes no reordering API, so clear+rewrite is
    the only way to match the new order); otherwise the dropped tracks are
    removed in place and the new ones appended.
    """
    old_ids = list(old_tidal_track_ids)
    new_ids = list(new_tidal_track_ids)
    old_set = set(old_ids)
    new_set = set(new_ids)

    if old_set == new_set:
        if old_ids == new_ids:
            log.info("No changes to write to Tidal playlist")
        else:
            log.info("Playlist reordered; rewriting to match the new order")
            await asyncio.to_thread(clear_tidal_playlist, playlist)
            await asyncio.to_thread(
                add_multiple_tracks_to_playlist, playlist, new_ids
            )
    else:
        to_add = [tid for tid in new_ids if tid not in old_set]
        to_remove = [i for i, tid in enumerate(old_ids) if tid not in new_set]
        if to_remove:
            await asyncio.to_thread(remove_tracks_from_playlist, playlist, to_remove)
        if to_add:
            await asyncio.to_thread(add_multiple_tracks_to_playlist, playlist, to_add)
        if not to_add and not to_remove:
            log.info("No changes to write to Tidal playlist")
