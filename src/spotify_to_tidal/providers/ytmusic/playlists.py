"""Browse helpers for YT Music: list playlists, fetch tracks, count likes."""

from __future__ import annotations

import re
from typing import Any

__all__ = [
    "LIKED_SONGS_ID",
    "safe_int",
    "yt_artist_names",
    "yt_duration_ms",
    "get_user_playlists",
    "get_liked_songs_count",
    "get_playlist_tracks",
    "get_playlist_metadata",
]


# YouTube Music's special pseudo-playlist id for the user's liked songs.
LIKED_SONGS_ID = "LM"


# ---------------------------------------------------------------------------
# Pure helpers (used by tests + by the search/score pipeline)
# ---------------------------------------------------------------------------
def safe_int(val: Any) -> int:
    """Best-effort conversion of YT Music's noisy track counts to an int."""
    if not val:
        return 0
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        return int(val)
    if isinstance(val, str):
        match = re.search(r"\d+[\d,.]*", val)
        if match:
            clean = "".join(c for c in match.group(0) if c.isdigit())
            if clean:
                return int(clean)
    return 0


def yt_artist_names(track: dict) -> list[str]:
    return [a.get("name", "") for a in (track.get("artists") or []) if a.get("name")]


def yt_duration_ms(track: dict) -> int:
    return int(track.get("duration_seconds") or 0) * 1000


# ---------------------------------------------------------------------------
# Library API wrappers
# ---------------------------------------------------------------------------
def get_user_playlists(yt_session) -> list[dict]:
    """Return a flat list of playlists with a ``Liked Songs`` entry at the top.

    Each entry is ``{"id", "name", "count", "is_liked"}``.
    """
    out: list[dict] = []
    try:
        playlists = yt_session.get_library_playlists(limit=None) or []
    except Exception as e:  # pragma: no cover - surface to caller
        raise RuntimeError(f"Error loading YT Music playlists: {e}") from e
    for pl in playlists:
        count_val = pl.get("count") or pl.get("trackCount") or pl.get("description", "")
        out.append(
            {
                "id": pl.get("playlistId") or pl.get("id") or "",
                "name": pl.get("title", "(untitled)"),
                "count": safe_int(count_val),
                "is_liked": False,
            }
        )
    out.insert(
        0,
        {
            "id": LIKED_SONGS_ID,
            "name": "Liked Songs",
            "count": get_liked_songs_count(yt_session),
            "is_liked": True,
        },
    )
    out.sort(key=lambda p: (not p["is_liked"], -p["count"], p["name"].lower()))
    return out


def get_liked_songs_count(yt_session) -> int:
    try:
        liked = yt_session.get_liked_songs(limit=1) or {}
    except Exception:  # noqa: BLE001
        return 0
    count_val = liked.get("trackCount") or liked.get("count")
    if count_val is not None:
        return safe_int(count_val)
    return len(liked.get("tracks", []) or [])


def get_playlist_tracks(yt_session, playlist_id: str) -> list[dict]:
    if playlist_id == LIKED_SONGS_ID:
        result = yt_session.get_liked_songs(limit=None) or {}
    else:
        result = yt_session.get_playlist(playlist_id, limit=None) or {}
    return list(result.get("tracks", []) or [])


def get_playlist_metadata(yt_session, playlist_id: str) -> dict:
    if playlist_id == LIKED_SONGS_ID:
        return {
            "id": LIKED_SONGS_ID,
            "name": "Liked Songs",
            "count": get_liked_songs_count(yt_session),
            "description": "Your liked songs on YouTube Music",
        }
    pl = yt_session.get_playlist(playlist_id, limit=1) or {}
    return {
        "id": pl.get("id") or pl.get("playlistId") or playlist_id,
        "name": pl.get("title", "(untitled)"),
        "count": safe_int(pl.get("trackCount") or pl.get("count")),
        "description": pl.get("description", "") or "",
    }
