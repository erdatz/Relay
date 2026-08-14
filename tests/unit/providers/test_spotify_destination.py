"""Tests for Spotify destination helpers (providers/spotify/destination.py)."""

from spotify_to_tidal.providers.spotify.destination import (
    add_tracks_to_playlist,
    create_playlist,
    playlist_track_ids,
)


class TestCreatePlaylist:
    def test_creates_private_playlist_for_current_user(self, mocker):
        spotify = mocker.Mock()
        spotify.me.return_value = {"id": "user123"}
        result = create_playlist(spotify, "Mi playlist", description="Desc")
        spotify.user_playlist_create.assert_called_once_with(
            "user123", "Mi playlist", public=False, description="Desc"
        )
        assert result == spotify.user_playlist_create.return_value


class TestAddTracksToPlaylist:
    def test_adds_all_tracks_in_one_call_when_under_limit(self, mocker):
        spotify = mocker.Mock()
        ids = [f"id{i}" for i in range(50)]
        add_tracks_to_playlist(spotify, "pl1", ids)
        spotify.user_playlist_add_tracks.assert_called_once_with("pl1", ids)

    def test_chunks_over_one_hundred_tracks(self, mocker):
        spotify = mocker.Mock()
        ids = [f"id{i}" for i in range(250)]
        add_tracks_to_playlist(spotify, "pl1", ids)
        calls = [c.args[1] for c in spotify.user_playlist_add_tracks.call_args_list]
        assert len(calls) == 3
        assert [len(c) for c in calls] == [100, 100, 50]

    def test_empty_list_is_a_noop(self, mocker):
        spotify = mocker.Mock()
        add_tracks_to_playlist(spotify, "pl1", [])
        spotify.user_playlist_add_tracks.assert_not_called()


class TestPlaylistTrackIds:
    def _fake_playlist_tracks(self, items):
        def _page(playlist_id, offset=0, **_):
            return {"items": items[offset : offset + 3], "next": bool(items[offset + 3 :])}

        return _page

    def test_pages_and_collects_ids(self, mocker):
        items = [
            {"track": {"id": "a"}},
            {"track": {"id": "b"}},
            {"track": {"id": "c"}},
            {"track": {"id": "d"}},
        ]
        spotify = mocker.Mock()
        spotify.playlist_tracks.side_effect = self._fake_playlist_tracks(items)
        assert playlist_track_ids(spotify, "pl1") == {"a", "b", "c", "d"}

    def test_ignores_null_tracks(self, mocker):
        items = [{"track": {"id": "a"}}, {"track": None}, {"track": {"id": None}}]
        spotify = mocker.Mock()
        spotify.playlist_tracks.side_effect = self._fake_playlist_tracks(items)
        assert playlist_track_ids(spotify, "pl1") == {"a"}
