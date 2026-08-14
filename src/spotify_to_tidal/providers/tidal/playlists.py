"""Async helpers to page through Tidal collections."""

from __future__ import annotations

import asyncio
import math
import sys
from typing import List, Mapping

import tidalapi
from tqdm.asyncio import tqdm as atqdm

__all__ = [
    "get_all_favorites",
    "get_all_playlists",
    "get_all_playlist_tracks",
    "get_tidal_playlists_by_name",
]


async def _get_all_chunks(
    url: str,
    session: tidalapi.Session,
    parser,
    params: dict | None = None,
) -> List:
    """Fan out the pagination of an arbitrary Tidal endpoint in parallel."""
    params = dict(params or {})

    def _make_request(offset: int = 0) -> dict:
        new_params = dict(params)
        new_params["offset"] = offset
        return session.request.map_request(url, params=new_params)

    first_chunk_raw = _make_request()
    limit = first_chunk_raw["limit"]
    total = first_chunk_raw["totalNumberOfItems"]
    items = session.request.map_json(first_chunk_raw, parse=parser)

    if len(items) < total:
        offsets = [limit * n for n in range(1, math.ceil(total / limit))]
        extra = await atqdm.gather(
            *[
                asyncio.to_thread(
                    lambda off: session.request.map_json(
                        _make_request(off), parse=parser
                    ),
                    off,
                )
                for off in offsets
            ],
            desc="Fetching additional data chunks",
        )
        for chunk in extra:
            items.extend(chunk)
    return items


async def get_all_favorites(
    favorites: tidalapi.Favorites,
    order: str = "NAME",
    order_direction: str = "ASC",
    chunk_size: int = 100,
) -> List[tidalapi.Track]:
    """Return every favorite track from a Tidal user."""
    params = {
        "limit": chunk_size,
        "order": order,
        "orderDirection": order_direction,
    }
    return await _get_all_chunks(
        f"{favorites.base_url}/tracks",
        session=favorites.session,
        parser=favorites.session.parse_track,
        params=params,
    )


async def get_all_playlists(
    user: tidalapi.User, chunk_size: int = 10
) -> List[tidalapi.Playlist]:
    """Return every playlist of a Tidal user."""
    print("Loading playlists from Tidal user", file=sys.stderr)
    params = {"limit": chunk_size}
    return await _get_all_chunks(
        f"users/{user.id}/playlists",
        session=user.session,
        parser=user.playlist.parse_factory,
        params=params,
    )


async def get_all_playlist_tracks(
    playlist: tidalapi.Playlist, chunk_size: int = 20
) -> List[tidalapi.Track]:
    """Return every track of a Tidal playlist."""
    print(f"Loading tracks from Tidal playlist '{playlist.name}'", file=sys.stderr)
    params = {"limit": chunk_size}
    return await _get_all_chunks(
        f"{playlist._base_url % playlist.id}/tracks",
        session=playlist.session,
        parser=playlist.session.parse_track,
        params=params,
    )


def get_tidal_playlists_by_name(
    tidal_session: tidalapi.Session,
) -> Mapping[str, tidalapi.Playlist]:
    """Synchronous helper used by the CLI dispatcher (blocks on asyncio.run)."""
    playlists = asyncio.run(get_all_playlists(tidal_session.user))
    return {p.name: p for p in playlists}
