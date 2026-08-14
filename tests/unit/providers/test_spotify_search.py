"""Tests for Spotify search helpers (providers/spotify/search.py)."""

from spotify_to_tidal.providers.spotify.search import search_spotify_tracks


class TestSearchSpotifyTracks:
    def test_returns_track_items(self, mocker):
        spotify = mocker.Mock()
        track = {"id": "1", "name": "Song"}
        spotify.search.return_value = {"tracks": {"items": [track, None]}}
        result = search_spotify_tracks(spotify, "Song Artist")
        assert result == [track]
        spotify.search.assert_called_once()

    def test_passes_query_type_and_limit(self, mocker):
        spotify = mocker.Mock()
        spotify.search.return_value = {"tracks": {"items": []}}
        search_spotify_tracks(spotify, "query here", limit=7)
        _, kwargs = spotify.search.call_args
        assert kwargs["q"] == "query here"
        assert kwargs["type"] == "track"
        assert kwargs["limit"] == 7

    def test_empty_result_is_empty_list(self, mocker):
        spotify = mocker.Mock()
        spotify.search.return_value = {"tracks": {"items": []}}
        assert search_spotify_tracks(spotify, "x") == []
