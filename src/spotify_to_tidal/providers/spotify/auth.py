"""Spotify OAuth helper."""

from __future__ import annotations

import logging
import sys

import spotipy

__all__ = ["SPOTIFY_SCOPES", "open_spotify_session"]

log = logging.getLogger(__name__)

SPOTIFY_SCOPES = "playlist-read-private, user-library-read"


def open_spotify_session(config: dict) -> spotipy.Spotify:
    """Build a logged-in :class:`spotipy.Spotify` client.

    ``config`` is the ``spotify:`` section of ``config.yml``. Exits the
    process on authentication failure — same behaviour as the legacy
    implementation.
    """
    credentials_manager = spotipy.SpotifyOAuth(
        username=config["username"],
        scope=SPOTIFY_SCOPES,
        client_id=config["client_id"],
        client_secret=config["client_secret"],
        redirect_uri=config["redirect_uri"],
        requests_timeout=2,
        open_browser=config.get("open_browser", True),
    )
    try:
        credentials_manager.get_access_token(as_dict=False)
    except spotipy.SpotifyOauthError:
        log.error(
            "Error opening Spotify sesion; could not get token for username: %s",
            config["username"],
        )
        sys.exit(
            "Error opening Spotify sesion; could not get token for username: "
            "{}".format(config["username"])
        )
    return spotipy.Spotify(oauth_manager=credentials_manager)
