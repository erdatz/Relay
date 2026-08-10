"""Tests for :mod:`spotify_to_tidal.providers.tidal.auth`."""

import os

import tidalapi
import yaml

from spotify_to_tidal.providers.tidal.auth import open_tidal_session


def test_open_tidal_session_recovers_from_corrupt_session_file(tmp_path, mocker):
    """A truncated session file must fall back to a fresh OAuth flow."""
    session_file = tmp_path / ".session.yml"
    session_file.write_text("token_type: !!garbage [unclosed", encoding="utf-8")

    mock_session = mocker.patch(
        "spotify_to_tidal.providers.tidal.auth.tidalapi.Session", autospec=True
    )
    instance = mock_session.return_value
    instance.load_oauth_session.return_value = False
    # The real OAuth flow returns a (login, future) tuple; a bare MagicMock
    # cannot be tuple-unpacked, so hand the module a real tuple.
    login = mocker.Mock()
    login.verification_uri_complete = "https://tidal.example/verify"
    future = mocker.Mock()
    future.result = lambda: None
    instance.login_oauth.return_value = (login, future)
    # The real Session sets these dynamically during the OAuth flow; the
    # autospec mock does not expose them, so the token write needs them set.
    instance.session_id = 1
    instance.token_type = "Bearer"
    instance.access_token = "acc"
    instance.refresh_token = "ref"
    mocker.patch("webbrowser.open")

    session = open_tidal_session(session_file=str(session_file))

    instance.load_oauth_session.assert_not_called()
    instance.login_oauth.assert_called_once()
    assert session is instance


def test_open_tidal_session_restores_valid_tokens(tmp_path, mocker):
    session_file = tmp_path / ".session.yml"
    session_file.write_text(
        yaml.safe_dump(
            {
                "token_type": "Bearer",
                "access_token": "acc",
                "refresh_token": "ref",
            }
        ),
        encoding="utf-8",
    )

    mock_session = mocker.patch(
        "spotify_to_tidal.providers.tidal.auth.tidalapi.Session", autospec=True
    )
    instance = mock_session.return_value
    instance.load_oauth_session.return_value = True

    session = open_tidal_session(session_file=str(session_file))

    instance.load_oauth_session.assert_called_once_with(
        token_type="Bearer", access_token="acc", refresh_token="ref"
    )
    instance.login_oauth.assert_not_called()
    assert session is instance


def test_open_tidal_session_writes_tokens_with_private_perms(tmp_path, mocker):
    session_file = tmp_path / ".session.yml"

    mock_session = mocker.patch(
        "spotify_to_tidal.providers.tidal.auth.tidalapi.Session", autospec=True
    )
    instance = mock_session.return_value
    instance.load_oauth_session.return_value = False
    login = mocker.Mock()
    login.verification_uri_complete = "https://tidal.example/verify"
    future = mocker.Mock()
    future.result = lambda: None
    instance.login_oauth.return_value = (login, future)
    instance.session_id = 1
    instance.token_type = "Bearer"
    instance.access_token = "acc"
    instance.refresh_token = "ref"
    mocker.patch("webbrowser.open")

    open_tidal_session(session_file=str(session_file))

    written = yaml.safe_load(session_file.read_text(encoding="utf-8"))
    assert written["access_token"] == instance.access_token
    if os.name == "posix":
        assert (session_file.stat().st_mode & 0o777) == 0o600
    else:
        # Windows reports st_mode as 0o666 regardless of the chmod bits.
        assert session_file.exists()
