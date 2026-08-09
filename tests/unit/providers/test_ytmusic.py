"""Tests for :mod:`spotify_to_tidal.providers.ytmusic`."""

import pytest

from spotify_to_tidal.providers.ytmusic import (
    LIKED_SONGS_ID,
    get_playlist_metadata,
    get_user_playlists,
    safe_int,
)
from spotify_to_tidal.providers.ytmusic.adapters import (
    ytmusic_track_to_spotify_dict,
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


def test_ytmusic_track_to_spotify_dict_minimum_shape():
    yt_track = {
        "videoId": "abc123",
        "title": "Song",
        "artists": [{"name": "A", "id": "a1"}, {"name": "B"}],
        "duration_seconds": 180,
        "year": 2020,
        "album": {"id": "alb1", "name": "Album"},
    }
    sp = ytmusic_track_to_spotify_dict(yt_track)
    assert sp["id"] == "abc123"
    assert sp["name"] == "Song"
    assert sp["duration_ms"] == 180_000
    assert sp["external_ids"] == {}
    assert "youtube" in sp["external_urls"]
    assert sp["uri"] == "ytmusic:track:abc123"
    assert [a["name"] for a in sp["artists"]] == ["A", "B"]
    assert sp["album"]["name"] == "Album"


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
