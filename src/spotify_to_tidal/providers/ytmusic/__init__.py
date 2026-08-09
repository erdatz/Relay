"""YouTube Music provider — auth, browsing and Spotify-shape adapter."""

from .adapters import ytmusic_track_to_spotify_dict
from .auth import (
    clean_ytmusic_headers_file,
    open_ytmusic_session,
    refresh_ytmusic_browser_auth,
)
from .playlists import (
    LIKED_SONGS_ID,
    get_liked_songs_count,
    get_playlist_metadata,
    get_playlist_tracks,
    get_user_playlists,
    safe_int,
    yt_artist_names,
    yt_duration_ms,
)
from .search import SearchStats, search_tidal_candidates

__all__ = [
    "LIKED_SONGS_ID",
    "SearchStats",
    "clean_ytmusic_headers_file",
    "get_liked_songs_count",
    "get_playlist_metadata",
    "get_playlist_tracks",
    "get_user_playlists",
    "open_ytmusic_session",
    "refresh_ytmusic_browser_auth",
    "safe_int",
    "search_tidal_candidates",
    "yt_artist_names",
    "yt_duration_ms",
    "ytmusic_track_to_spotify_dict",
]
