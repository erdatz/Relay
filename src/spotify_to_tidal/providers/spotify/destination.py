"""Write-side helpers for Spotify playlists.

The provider layer is the only one that imports the SDK, so every
function here is a thin wrapper around ``spotipy`` calls — orchestration
(concurrency, retries, progress) lives in the services layer.

Only playlist scopes are required: these routes write into playlists of
the authenticated account (create / add tracks); the favorites of the
destination account are never modified.
"""

from __future__ import annotations

from typing import Any

import spotipy

__all__ = [
    "add_tracks_to_playlist",
    "create_playlist",
    "playlist_track_ids",
]

# Spotify caps a single add at 100 track URIs.
ADD_TRACKS_CHUNK = 100


def create_playlist(
    spotify: spotipy.Spotify, name: str, description: str = ""
) -> dict:
    """Create a private playlist for the current user and return its dict."""
    user_id = spotify.me()["id"]
    return spotify.user_playlist_create(
        user_id, name, public=False, description=description
    )


def add_tracks_to_playlist(
    spotify: spotipy.Spotify, playlist_id: str, track_ids: list[str]
) -> None:
    """Add track ids to a playlist, chunked at the API limit (no-op if empty)."""
    for start in range(0, len(track_ids), ADD_TRACKS_CHUNK):
        chunk = track_ids[start : start + ADD_TRACKS_CHUNK]
        spotify.user_playlist_add_tracks(playlist_id, chunk)


def playlist_track_ids(
    spotify: spotipy.Spotify, playlist_id: str
) -> set[str]:
    """Return every track id currently in a playlist (for dedup)."""
    ids: set[str] = set()
    offset = 0
    while True:
        page = spotify.playlist_tracks(playlist_id, offset=offset)
        for item in page.get("items", []) or []:
            track = item.get("track")
            tid = (track or {}).get("id") if isinstance(track, dict) else None
            if tid:
                ids.add(tid)
        if not page.get("next") or not page.get("items"):
            break
        offset += len(page["items"])
    return ids
