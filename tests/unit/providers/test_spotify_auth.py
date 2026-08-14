"""Tests for :mod:`spotify_to_tidal.providers.spotify.auth`."""

import pytest
import spotipy

from spotify_to_tidal.providers.spotify.auth import (
    SPOTIFY_SCOPES,
    SpotifyAuthError,
    open_spotify_session,
)


def test_open_spotify_session_builds_client_with_oauth(mocker):
    mock_oauth = mocker.patch(
        "spotify_to_tidal.providers.spotify.auth.spotipy.SpotifyOAuth", autospec=True
    )
    mock_spotify = mocker.patch(
        "spotify_to_tidal.providers.spotify.auth.spotipy.Spotify", autospec=True
    )

    mock_oauth.return_value.get_access_token.return_value = "mock_access_token"

    config = {
        "username": "test_user",
        "client_id": "id",
        "client_secret": "secret",
        "redirect_uri": "http://127.0.0.1/",
        "open_browser": True,
    }
    session = open_spotify_session(config)

    mock_oauth.assert_called_once_with(
        username="test_user",
        scope=SPOTIFY_SCOPES,
        client_id="id",
        client_secret="secret",
        redirect_uri="http://127.0.0.1/",
        requests_timeout=2,
        open_browser=True,
        cache_path=f".cache-{config['username']}",
    )
    mock_spotify.assert_called_once_with(oauth_manager=mock_oauth.return_value)
    assert session is mock_spotify.return_value


def test_open_spotify_session_uses_explicit_cache_file(mocker):
    """Per-account sessions (source/target) override the username cache."""
    mock_oauth = mocker.patch(
        "spotify_to_tidal.providers.spotify.auth.spotipy.SpotifyOAuth", autospec=True
    )
    mocker.patch(
        "spotify_to_tidal.providers.spotify.auth.spotipy.Spotify", autospec=True
    )
    mock_oauth.return_value.get_access_token.return_value = "mock_access_token"

    config = {
        "username": "test_user",
        "client_id": "id",
        "client_secret": "secret",
        "redirect_uri": "http://127.0.0.1/",
    }
    open_spotify_session(config, cache_file=".cache-spotify-source")

    assert mock_oauth.call_args.kwargs["cache_path"] == ".cache-spotify-source"


def test_open_spotify_session_raises_on_oauth_error(mocker):
    """Auth failure raises — the cli/scripts decide whether to exit."""
    mock_oauth = mocker.patch(
        "spotify_to_tidal.providers.spotify.auth.spotipy.SpotifyOAuth", autospec=True
    )
    mock_oauth.return_value.get_access_token.side_effect = (
        spotipy.SpotifyOauthError("mock")
    )
    mock_exit = mocker.patch("sys.exit")

    with pytest.raises(SpotifyAuthError) as exc_info:
        open_spotify_session(
            {
                "username": "test_user",
                "client_id": "id",
                "client_secret": "secret",
                "redirect_uri": "http://127.0.0.1/",
            }
        )
    assert "test_user" in str(exc_info.value)
    mock_exit.assert_not_called()
