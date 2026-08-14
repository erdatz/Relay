"""Spotify provider — wraps ``spotipy`` for auth + playlist fetching."""

from .auth import SPOTIFY_SCOPES, SpotifyAuthError, open_spotify_session
from .playlists import (
    fetch_all_from_chunks,
    fetch_favorite_tracks,
    fetch_playlist_tracks,
    fetch_user_playlists,
)

__all__ = [
    "SPOTIFY_SCOPES",
    "SpotifyAuthError",
    "open_spotify_session",
    "fetch_all_from_chunks",
    "fetch_favorite_tracks",
    "fetch_playlist_tracks",
    "fetch_user_playlists",
]
