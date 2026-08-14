"""Spotify OAuth helper."""

from __future__ import annotations

import logging

import spotipy

from spotify_to_tidal.infrastructure.session_paths import chmod_private, resolve_session_path

__all__ = ["SPOTIFY_SCOPES", "SpotifyAuthError", "open_spotify_session"]

log = logging.getLogger(__name__)

# Playlist scopes (read + write). The write scopes support the routes that
# create/update destination playlists (Spotify → Spotify, Tidal/YT → Spotify).
# Favorites of the destination account are never modified.
SPOTIFY_SCOPES = (
    "playlist-read-private, user-library-read, "
    "playlist-modify-public, playlist-modify-private"
)


class SpotifyAuthError(RuntimeError):
    """Raised when the Spotify OAuth token cannot be obtained.

    The provider never exits the process; the CLI / desktop shell decide
    how to surface the failure.
    """


def open_spotify_session(config: dict, cache_file: str | None = None) -> spotipy.Spotify:
    """Build a logged-in :class:`spotipy.Spotify` client.

    ``config`` is the ``spotify:`` section of ``config.yml``. When
    ``cache_file`` is given it overrides the default
    ``.cache-<username>`` path — the per-account sessions (source /
    target of the Spotify → Spotify route) use this. Raises
    :class:`SpotifyAuthError` on authentication failure — the callers
    (CLI commands / desktop shell) decide whether to exit.
    """
    cache_path = resolve_session_path(
        cache_file or f".cache-{config['username']}"
    )
    credentials_manager = spotipy.SpotifyOAuth(
        username=config["username"],
        scope=SPOTIFY_SCOPES,
        client_id=config["client_id"],
        client_secret=config["client_secret"],
        redirect_uri=config["redirect_uri"],
        requests_timeout=2,
        open_browser=config.get("open_browser", True),
        cache_path=cache_path,
    )
    try:
        credentials_manager.get_access_token(as_dict=False)
        chmod_private(cache_path)
    except spotipy.SpotifyOauthError as e:
        log.error(
            "Error opening Spotify session; could not get token for username: %s",
            config["username"],
        )
        raise SpotifyAuthError(
            "Error opening Spotify session; could not get token for username: "
            f"{config['username']}"
        ) from e
    return spotipy.Spotify(oauth_manager=credentials_manager)
