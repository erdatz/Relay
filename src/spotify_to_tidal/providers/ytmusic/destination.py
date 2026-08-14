"""Write-side helpers for YT Music (manual ``ytmusicapi`` sessions only).

The official YouTube Data adapter (:class:`..auth.YouTubeDataSession`) is
read-only by design — the desktop OAuth only requests
``youtube.readonly``. Routes that write into YouTube Music (create
playlists, add tracks) must run on a manual browser-headers session, so
every entry point here rejects non-``ytmusicapi`` sessions with a clear
:class:`YtMusicWriteError` instead of failing halfway through a sync.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    "YtMusicWriteError",
    "add_track_to_playlist",
    "create_playlist",
    "find_or_create_playlist_by_name",
    "playlist_track_video_ids",
    "require_manual_session",
    "search_ytmusic_songs",
]


class YtMusicWriteError(RuntimeError):
    """Raised when a write operation needs a manual YT Music session."""


def require_manual_session(yt_session: Any) -> None:
    """Reject sessions that cannot write playlists (YouTube Data API).

    Called by every write entry point and by the destination sync
    services at startup, so a read-only session fails before any work
    is done.
    """
    for method in ("create_playlist", "add_playlist_items", "search"):
        if not hasattr(yt_session, method):
            raise YtMusicWriteError(
                "Esta ruta necesita la conexión manual de YouTube Music "
                "(request headers del navegador). La conexión con Google "
                "solo permite leer."
            )


def create_playlist(yt_session: Any, name: str, description: str | None = None) -> str:
    """Create a playlist and return its id."""
    require_manual_session(yt_session)
    return yt_session.create_playlist(name, description=description)


def find_or_create_playlist_by_name(
    yt_session: Any, name: str, description: str | None = None
) -> str:
    """Return the id of the user's playlist named ``name``, creating it if
    missing (case-insensitive name lookup)."""
    require_manual_session(yt_session)
    target = name.strip().lower()
    for playlist in yt_session.get_library_playlists(limit=None) or []:
        title = (playlist.get("title") or "").strip().lower()
        if title == target:
            return playlist.get("playlistId") or playlist.get("id")
    return create_playlist(yt_session, name.strip(), description=description)


def playlist_track_video_ids(yt_session: Any, playlist_id: str) -> set[str]:
    """Return every video id currently in a playlist (for dedup)."""
    require_manual_session(yt_session)
    playlist = yt_session.get_playlist(playlist_id, limit=None) or {}
    ids: set[str] = set()
    for track in playlist.get("tracks", []) or []:
        video_id = track.get("videoId")
        if video_id:
            ids.add(video_id)
    return ids


def add_track_to_playlist(yt_session: Any, playlist_id: str, video_id: str) -> None:
    """Add one video to a playlist. Batched by the caller (services layer)."""
    require_manual_session(yt_session)
    yt_session.add_playlist_items(playlist_id, [video_id])


def search_ytmusic_songs(
    yt_session: Any, query: str, limit: int = 5
) -> list[dict]:
    """Search songs on YT Music; returns raw result dicts (``videoId`` etc.)."""
    require_manual_session(yt_session)
    results = yt_session.search(query, filter="songs", limit=limit) or []
    return [item for item in results if item and item.get("videoId")]
