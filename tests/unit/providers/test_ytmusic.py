"""Tests for :mod:`spotify_to_tidal.providers.ytmusic`."""

import pytest

from spotify_to_tidal.providers.ytmusic import (
    LIKED_SONGS_ID,
    get_playlist_metadata,
    get_user_playlists,
    safe_int,
)
from spotify_to_tidal.providers.ytmusic.auth import open_ytmusic_session


def test_safe_int_handles_noisy_strings():
    assert safe_int(None) == 0
    assert safe_int(18) == 18
    assert safe_int(18.9) == 18
    assert safe_int("18") == 18
    assert safe_int("1,942") == 1942
    assert safe_int("1.234") == 1234
    assert safe_int("Made for nelson Ledezma 50 songs") == 50
    assert safe_int("nelson Ledezma 18 tracks") == 18
    assert safe_int("no digits here") == 0
    assert safe_int("") == 0


def test_get_user_playlists_orders_and_marks_liked(mocker):
    yt = mocker.Mock()
    yt.get_library_playlists.return_value = [
        {"title": "memories.", "playlistId": "pl1", "count": "18"},
        {"title": "Favorite Songs", "playlistId": "pl2", "count": "1,942"},
        {
            "title": "Winter Recap '26", "playlistId": "pl3",
            "description": "Made for me 50 songs",
        },
        {"title": "Old Playlist", "id": "pl4", "count": 5},
    ]
    yt.get_liked_songs.return_value = {"tracks": [{"id": "t1"}, {"id": "t2"}]}

    playlists = get_user_playlists(yt)
    assert len(playlists) == 5
    # Liked songs always first
    assert playlists[0]["id"] == LIKED_SONGS_ID
    assert playlists[0]["is_liked"] is True
    # then descending by count
    counts = [p["count"] for p in playlists[1:]]
    assert counts == sorted(counts, reverse=True)


def test_get_playlist_metadata_liked(mocker):
    yt = mocker.Mock()
    yt.get_liked_songs.return_value = {"tracks": [{"id": "t1"}]}
    meta = get_playlist_metadata(yt, LIKED_SONGS_ID)
    assert meta["id"] == LIKED_SONGS_ID
    assert meta["count"] == 1


def test_get_playlist_metadata_regular(mocker):
    yt = mocker.Mock()
    yt.get_playlist.return_value = {
        "title": "Favorite Songs",
        "playlistId": "pl1",
        "trackCount": 1942,
        "description": "My favorites",
    }
    meta = get_playlist_metadata(yt, "pl1")
    assert meta["id"] == "pl1"
    assert meta["name"] == "Favorite Songs"
    assert meta["count"] == 1942
    assert meta["description"] == "My favorites"


def test_open_ytmusic_session_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        open_ytmusic_session("non_existent_file.json")


def test_open_ytmusic_session_runtime_error_wraps(mocker):
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.Path.exists", return_value=True
    )
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.clean_ytmusic_headers_file"
    )
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.YTMusic",
        side_effect=Exception("Initialization failed"),
    )
    with pytest.raises(RuntimeError) as exc_info:
        open_ytmusic_session("mock_headers.json")
    assert "Initialization failed" in str(exc_info.value)


def test_open_ytmusic_session_success(mocker):
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.Path.exists", return_value=True
    )
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.clean_ytmusic_headers_file"
    )
    mock_ytm = mocker.patch("spotify_to_tidal.providers.ytmusic.auth.YTMusic")
    yt = open_ytmusic_session("mock_headers.json", user="12345")
    mock_ytm.assert_called_once_with("mock_headers.json", user="12345")
    assert yt is mock_ytm.return_value


# --- OAuth path (CFG-1/CFG-2) -------------------------------------------------
def test_open_ytmusic_session_oauth_missing_creds_raises(mocker):
    """oauth.json without client_id/client_secret -> RuntimeError with the
    actionable message (auth.py wraps the inner ValueError; AC deviation
    flagged in design/tasks notes)."""
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.Path.exists", return_value=True
    )
    with pytest.raises(RuntimeError) as exc_info:
        open_ytmusic_session("oauth.json")
    message = str(exc_info.value)
    assert "client_id" in message
    assert "client_secret" in message
    assert "config.yml" in message


def test_open_ytmusic_session_oauth_with_creds_builds_credentials(mocker):
    """oauth.json + creds -> OAuthCredentials built with them and passed to
    YTMusic (user stays None)."""
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.Path.exists", return_value=True
    )
    mocker.patch("spotify_to_tidal.providers.ytmusic.auth.YTMusic")
    creds_mock = mocker.patch("ytmusicapi.OAuthCredentials")

    open_ytmusic_session(
        "oauth.json", client_id="cid", client_secret="csec"
    )

    creds_mock.assert_called_once_with("cid", "csec")
    from spotify_to_tidal.providers.ytmusic.auth import YTMusic as YTMusicReal

    YTMusicReal.assert_called_once_with(
        "oauth.json", user=None, oauth_credentials=creds_mock.return_value
    )


def test_open_ytmusic_session_oauth_skips_header_cleanup(mocker):
    """The browser-header auto-cleanup must NOT run for oauth.json files."""
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.Path.exists", return_value=True
    )
    clean_mock = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.clean_ytmusic_headers_file"
    )
    mocker.patch("spotify_to_tidal.providers.ytmusic.auth.YTMusic")
    mocker.patch("ytmusicapi.OAuthCredentials")

    open_ytmusic_session(
        "oauth.json", client_id="cid", client_secret="csec"
    )

    clean_mock.assert_not_called()


def test_open_ytmusic_session_prefers_official_access_token_without_auth_file(
    mocker, monkeypatch
):
    """Electron can pass a short-lived official token without writing it to disk."""
    monkeypatch.setenv("RELAY_YOUTUBE_ACCESS_TOKEN", "official-token")
    adapter = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.auth.YouTubeDataSession"
    )

    result = open_ytmusic_session("file-that-does-not-exist.json")

    adapter.assert_called_once_with("official-token")
    assert result is adapter.return_value
