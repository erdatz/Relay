"""Tests for YT Music destination helpers (providers/ytmusic/destination.py).

The destination requires a manual (ytmusicapi) session — the official
YouTube Data adapter is read-only and must be rejected with a clear
error instead of failing halfway through a sync.
"""

import pytest

from spotify_to_tidal.providers.ytmusic.destination import (
    YtMusicWriteError,
    add_track_to_playlist,
    create_playlist,
    find_or_create_playlist_by_name,
    playlist_track_video_ids,
    search_ytmusic_songs,
)


class _ReadOnlySession:
    """Duck-typed stand-in for YouTubeDataSession (no write methods)."""

    def search(self, *a, **k):
        raise AssertionError("should not be called")


class TestRequiresManualSession:
    def test_read_only_session_is_rejected(self):
        with pytest.raises(YtMusicWriteError):
            create_playlist(_ReadOnlySession(), "X")
        with pytest.raises(YtMusicWriteError):
            search_ytmusic_songs(_ReadOnlySession(), "X")


class TestCreatePlaylist:
    def test_creates_and_returns_id(self, mocker):
        yt = mocker.Mock()
        yt.create_playlist.return_value = "pl-new"
        assert create_playlist(yt, "Mi playlist", description="Desc") == "pl-new"
        yt.create_playlist.assert_called_once_with(
            "Mi playlist", description="Desc"
        )


class TestFindOrCreatePlaylistByName:
    def test_reuses_existing_playlist_case_insensitive(self, mocker):
        yt = mocker.Mock()
        yt.get_library_playlists.return_value = [
            {"playlistId": "pl1", "title": "Mi Playlist"},
            {"playlistId": "pl2", "title": "Otra"},
        ]
        assert find_or_create_playlist_by_name(yt, "mi playlist") == "pl1"
        yt.create_playlist.assert_not_called()

    def test_creates_when_missing(self, mocker):
        yt = mocker.Mock()
        yt.get_library_playlists.return_value = [{"playlistId": "pl1", "title": "Otra"}]
        yt.create_playlist.return_value = "pl-new"
        assert find_or_create_playlist_by_name(yt, "Nueva") == "pl-new"
        yt.create_playlist.assert_called_once_with("Nueva", description=None)

    def test_handles_empty_library(self, mocker):
        yt = mocker.Mock()
        yt.get_library_playlists.return_value = []
        yt.create_playlist.return_value = "pl-new"
        assert find_or_create_playlist_by_name(yt, "X") == "pl-new"


class TestPlaylistTrackVideoIds:
    def test_collects_video_ids(self, mocker):
        yt = mocker.Mock()
        yt.get_playlist.return_value = {
            "tracks": [
                {"videoId": "v1"},
                {"videoId": "v2"},
                {"videoId": None},
                {},
            ]
        }
        assert playlist_track_video_ids(yt, "pl1") == {"v1", "v2"}


class TestAddTrackToPlaylist:
    def test_adds_single_video(self, mocker):
        yt = mocker.Mock()
        add_track_to_playlist(yt, "pl1", "v1")
        yt.add_playlist_items.assert_called_once_with("pl1", ["v1"])


class TestSearchYtmusicSongs:
    def test_returns_song_results(self, mocker):
        yt = mocker.Mock()
        yt.search.return_value = [
            {"videoId": "v1", "title": "Song", "artists": [{"name": "A"}]}
        ]
        result = search_ytmusic_songs(yt, "Song A", limit=5)
        assert result == [{"videoId": "v1", "title": "Song", "artists": [{"name": "A"}]}]
        yt.search.assert_called_once_with("Song A", filter="songs", limit=5)

    def test_empty_results(self, mocker):
        yt = mocker.Mock()
        yt.search.return_value = []
        assert search_ytmusic_songs(yt, "x") == []
