"""Async helpers to page through Spotify endpoints in parallel."""

from __future__ import annotations

import asyncio
import math
import sys
from typing import Any, Callable, List

import spotipy
from tqdm.asyncio import tqdm as atqdm

__all__ = [
    "fetch_all_from_chunks",
    "fetch_playlist_tracks",
    "fetch_favorite_tracks",
    "fetch_user_playlists",
]


async def _page_through(
    fetch_function: Callable[[int], dict],
    *,
    extract: Callable[[dict], dict | None] | None = None,
    desc: str = "Fetching additional data chunks",
) -> List[dict]:
    """Generic async paginator for Spotify ``{items, next, total, limit}`` endpoints.

    The first page is fetched synchronously (to learn the total), the
    remaining pages are fanned out in parallel via ``asyncio.to_thread``.

    ``extract`` pulls the relevant dict out of each item — e.g. for the
    tracks endpoint, ``item["track"]``; for the playlists endpoint, the
    item itself. Defaults to "track or item", which matches both
    ``playlist_tracks`` and ``current_user_saved_tracks``.
    """
    if extract is None:
        def extract(item: dict) -> dict | None:
            return item.get("track") or item.get("item")

    output: list[dict] = []
    results = fetch_function(0)

    for item in results.get("items", []):
        extracted = extract(item)
        if extracted is not None:
            output.append(extracted)

    if results.get("next"):
        offsets = [
            results["limit"] * n
            for n in range(1, math.ceil(results["total"] / results["limit"]))
        ]
        sem = asyncio.Semaphore(8)

        async def _fetch_page(off: int) -> dict:
            async with sem:
                return await asyncio.to_thread(fetch_function, off)

        extra = await atqdm.gather(
            *[_fetch_page(off) for off in offsets],
            desc=desc,
        )
        for chunk in extra:
            for item in chunk.get("items", []):
                extracted = extract(item)
                if extracted is not None:
                    output.append(extracted)
    return output


async def fetch_all_from_chunks(fetch_function: Callable[[int], dict]) -> List[dict]:
    """Page through a Spotify endpoint whose items carry ``"track"`` or ``"item"``."""
    return await _page_through(fetch_function)


async def fetch_playlist_tracks(
    spotify: spotipy.Spotify, spotify_playlist: dict
) -> List[dict]:
    """Return every track of a Spotify playlist."""
    print(f"Loading tracks from Spotify playlist '{spotify_playlist['name']}'", file=sys.stderr)
    pid = spotify_playlist["id"]
    return await _page_through(
        lambda offset: spotify.playlist_tracks(playlist_id=pid, offset=offset)
    )


async def fetch_favorite_tracks(spotify: spotipy.Spotify) -> List[dict]:
    """Return the user's liked songs (most-recently-added first reversed)."""
    tracks = await _page_through(
        lambda offset: spotify.current_user_saved_tracks(offset=offset)
    )
    tracks.reverse()  # oldest first to keep playlist append order stable
    return tracks


async def fetch_user_playlists(
    spotify: spotipy.Spotify, excluded_ids: set[str] | None = None
) -> List[dict]:
    """Return all playlists owned by the current user, minus excluded ids."""
    excluded_ids = excluded_ids or set()
    print("Loading Spotify playlists", file=sys.stderr)
    items = await _page_through(
        lambda offset: spotify.current_user_playlists(offset=offset),
        extract=lambda item: item,
    )
    user_id = spotify.current_user()["id"]

    return [
        p
        for p in items
        if p
        and p.get("owner", {}).get("id") == user_id
        and p["id"] not in excluded_ids
    ]
