"""Search helpers for Spotify tracks (destinations that match by query)."""

from __future__ import annotations

from typing import Any

import spotipy

__all__ = ["search_spotify_tracks"]


def search_spotify_tracks(
    spotify: spotipy.Spotify, query: str, limit: int = 5
) -> list[dict]:
    """Search Spotify tracks by ``query`` and return the raw track dicts.

    ``None`` entries (Spotify occasionally returns them inside search
    results) are dropped. The caller scores the dicts with the generic
    matcher.
    """
    payload = spotify.search(q=query, type="track", limit=limit)
    items = (payload.get("tracks") or {}).get("items") or []
    return [track for track in items if track]
