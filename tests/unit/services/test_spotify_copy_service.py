"""Tests for the Spotify → Spotify copy service (stats, dedup, cancel)."""

from spotify_to_tidal.services.spotify_copy_service import (
    SPOTIFY_LIKED_SENTINEL,
    copy_spotify_playlist_between_accounts_wrapper,
)


def _track_dicts(n: int, start: int = 0) -> list[dict]:
    return [
        {
            "id": f"track{start + i:02d}",
            "name": f"Track {start + i}",
            "artists": [{"name": f"Artist {start + i}"}],
            "duration_ms": 200000,
        }
        for i in range(n)
    ]


def _patch_provider_helpers(mocker):
    mocker.patch("spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks")
    mocker.patch("spotify_to_tidal.services.spotify_copy_service.fetch_playlist_tracks")
    mocker.patch("spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists")
    mocker.patch("spotify_to_tidal.services.spotify_copy_service.write_not_found_txt")


def _created_playlist(target):
    """Configurar el mock para que crear la playlist destino devuelva un dict."""
    target.user_playlist_create.return_value = {"id": "dest-pl", "name": "Destino"}
    return target


def _empty_stats(skipped=0, source_total=0):
    return {
        "matched": 0,
        "total": 0,
        "not_found": 0,
        "cancelled": False,
        "skipped": skipped,
        "source_total": source_total,
        "failed": [],
    }


class TestFavoritesCopy:
    def test_favorites_copy_creates_playlist_and_adds_all(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        _patch_provider_helpers(mocker)
        _created_playlist(target)
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
            return_value=_track_dicts(120),
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists",
            return_value=[],
        )
        target.playlist_tracks.return_value = {"items": [], "next": None}

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source, target, SPOTIFY_LIKED_SENTINEL, target_name="Mis favoritos"
        )

        # Playlist creada privada para el usuario destino.
        target.user_playlist_create.assert_called_once()
        assert target.user_playlist_create.call_args.args[1] == "Mis favoritos"
        assert target.user_playlist_create.call_args.kwargs["public"] is False
        # 120 tracks en dos llamadas de add (chunk de 100).
        sent = [
            tid
            for call in target.user_playlist_add_tracks.call_args_list
            for tid in call.args[1]
        ]
        assert sent == [f"track{i:02d}" for i in range(120)]
        assert stats["matched"] == 120
        assert stats["total"] == 120
        assert stats["not_found"] == 0
        assert stats["skipped"] == 0
        assert stats["source_total"] == 120
        assert stats["cancelled"] is False

    def test_favorites_copy_skips_tracks_already_in_destination(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        _patch_provider_helpers(mocker)
        _created_playlist(target)
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
            return_value=_track_dicts(10),
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists",
            return_value=[{"id": "dest", "name": "Mis favoritos", "owner": {"id": "x"}}],
        )
        target.playlist_tracks.return_value = {
            "items": [{"track": {"id": f"track{i:02d}"}} for i in range(4)],
            "next": None,
        }

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source, target, SPOTIFY_LIKED_SENTINEL, target_name="Mis favoritos"
        )

        target.user_playlist_create.assert_not_called()
        sent = [
            tid
            for call in target.user_playlist_add_tracks.call_args_list
            for tid in call.args[1]
        ]
        assert sent == [f"track{i:02d}" for i in range(4, 10)]
        assert stats["skipped"] == 4
        assert stats["source_total"] == 10

    def test_existing_target_mode_adds_to_given_playlist(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        _patch_provider_helpers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
            return_value=_track_dicts(5),
        )
        target.playlist_tracks.return_value = {"items": [], "next": None}

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source,
            target,
            SPOTIFY_LIKED_SENTINEL,
            target_mode="existing",
            target_id="existing-pl",
        )

        target.user_playlist_create.assert_not_called()
        assert target.user_playlist_add_tracks.call_args.args[0] == "existing-pl"
        assert stats["matched"] == 5


class TestPlaylistCopy:
    def test_playlist_copy_by_id(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        _patch_provider_helpers(mocker)
        _created_playlist(target)
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_playlist_tracks",
            return_value=_track_dicts(3),
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists",
            return_value=[],
        )
        target.playlist_tracks.return_value = {"items": [], "next": None}

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source, target, "37i9dQZF1DXcBWIGoYBM5M", target_name="Copia"
        )

        assert source.playlist_tracks is not None
        assert stats == {
            "matched": 3,
            "total": 3,
            "not_found": 0,
            "cancelled": False,
            "skipped": 0,
            "source_total": 3,
            "failed": [],
        }


class TestCancelAndFailures:
    def test_cancel_stops_between_chunks(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        _patch_provider_helpers(mocker)
        _created_playlist(target)
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
            return_value=_track_dicts(250),
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists",
            return_value=[],
        )
        target.playlist_tracks.return_value = {"items": [], "next": None}

        calls = {"n": 0}

        def cancel_on_second_check() -> bool:
            calls["n"] += 1
            return calls["n"] >= 2

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source,
            target,
            SPOTIFY_LIKED_SENTINEL,
            target_name="X",
            cancel_check=cancel_on_second_check,
        )

        assert stats["cancelled"] is True
        assert stats["matched"] == 100  # primer chunk completado
        assert stats["total"] == 250

    def test_add_failures_reported_with_details(self, mocker):
        source = mocker.Mock()
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        _patch_provider_helpers(mocker)
        _created_playlist(target)
        writer = mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.write_not_found_txt"
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
            return_value=_track_dicts(3),
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_copy_service.fetch_user_playlists",
            return_value=[],
        )
        target.playlist_tracks.return_value = {"items": [], "next": None}
        target.user_playlist_add_tracks.side_effect = RuntimeError("boom")

        stats = copy_spotify_playlist_between_accounts_wrapper(
            source, target, SPOTIFY_LIKED_SENTINEL, target_name="X"
        )

        assert stats["matched"] == 0
        assert stats["not_found"] == 3
        assert stats["failed"] == [
            {"id": "track00", "name": "Track 0", "artist": "Artist 0"},
            {"id": "track01", "name": "Track 1", "artist": "Artist 1"},
            {"id": "track02", "name": "Track 2", "artist": "Artist 2"},
        ]
        assert writer.call_args.args[1] == "X"


def test_empty_source_is_zero_work(mocker):
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.spotify_copy_service.fetch_favorite_tracks",
        return_value=[],
    )

    stats = copy_spotify_playlist_between_accounts_wrapper(
        source, target, SPOTIFY_LIKED_SENTINEL, target_name="X"
    )

    assert stats == _empty_stats()
