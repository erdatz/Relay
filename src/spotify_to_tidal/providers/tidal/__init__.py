"""Tidal provider — wraps ``tidalapi`` for auth, browsing and search."""

from .auth import open_tidal_session
from .patches import (
    add_multiple_tracks_to_playlist,
    clear_tidal_playlist,
    remove_indices_from_playlist,
    remove_tracks_from_playlist,
    safe_reparse,
)
from .playlists import (
    get_all_favorites,
    get_all_playlist_tracks,
    get_all_playlists,
    get_tidal_playlists_by_name,
)
from .search import tidal_search

__all__ = [
    "open_tidal_session",
    "tidal_search",
    "get_all_favorites",
    "get_all_playlists",
    "get_all_playlist_tracks",
    "get_tidal_playlists_by_name",
    "add_multiple_tracks_to_playlist",
    "clear_tidal_playlist",
    "remove_indices_from_playlist",
    "safe_reparse",
]
