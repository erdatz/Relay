"""Tests for the YT Music sync service (dedup logic)."""

import pytest

from spotify_to_tidal.services.ytmusic_sync_service import (
    sync_ytmusic_to_tidal_wrapper,
)


def test_sync_skips_already_present_tracks(mocker):
    yt = mocker.Mock()
    tidal = mocker.Mock()

    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.get_playlist_metadata",
        return_value={"name": "test_playlist"},
    )

    matched = [
        {"yt_id": "yt1", "tidal_id": 111},
        {"yt_id": "yt2", "tidal_id": 222},
    ]
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.analyze_ytmusic_against_tidal",
        return_value=(matched, [], {"matched": 2, "total": 2}),
    )

    existing_track = mocker.Mock()
    existing_track.id = 111
    target_pl = mocker.Mock()
    target_pl.name = "test_playlist"
    tidal.user.playlists.return_value = [target_pl]
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=[existing_track],
    )

    mock_add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )

    sync_ytmusic_to_tidal_wrapper(
        yt,
        tidal,
        playlist_id="test_id",
        target_playlist_name="test_playlist",
        output_dir="",
    )

    # Only the new id (222) should be added; 111 was already in the playlist
    mock_add.assert_called_once_with(target_pl, [222])


def test_sync_governs_playlist_listing_read_and_write_calls(mocker):
    class RecordingGovernor:
        def __init__(self):
            self.functions = []

        def call(self, function, *args, **kwargs):
            self.functions.append(function)
            return function(*args, **kwargs)

        def snapshot(self):
            return {}

    yt = mocker.Mock()
    tidal = mocker.Mock()
    governor = RecordingGovernor()
    target = mocker.Mock()
    target.name = "test_playlist"
    target.tracks.return_value = []
    tidal.user.playlists.return_value = [target]
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.get_playlist_metadata",
        return_value={"name": "test_playlist"},
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.analyze_ytmusic_against_tidal",
        return_value=([{"tidal_id": 222}], [], {"matched": 1, "total": 1}),
    )
    add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )

    sync_ytmusic_to_tidal_wrapper(
        yt,
        tidal,
        playlist_id="test_id",
        output_dir="",
        request_governor=governor,
    )

    assert tidal.user.playlists in governor.functions
    assert target.tracks in governor.functions
    add.assert_called_once_with(target, [222], request_governor=governor)


def test_sync_does_not_modify_playlist_after_tidal_search_outage(mocker):
    yt = mocker.Mock()
    tidal = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.get_playlist_metadata",
        return_value={"name": "test_playlist"},
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.analyze_ytmusic_against_tidal",
        return_value=(
            [{"tidal_id": 222}],
            [{"yt_id": "v2", "reason": "tidal-unavailable"}],
            {"matched": 1, "total": 2, "tidal_unavailable": 1},
        ),
    )

    with pytest.raises(RuntimeError, match="no playlist changes were made"):
        sync_ytmusic_to_tidal_wrapper(
            yt,
            tidal,
            playlist_id="test_id",
            output_dir="",
        )

    tidal.user.playlists.assert_not_called()


def test_process_one_track_skips_negative_cache_on_search_errors(
    mocker, tmp_path
):
    """A network failure during Tidal search must not write a 7-day
    negative cache entry for the track."""
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase
    from spotify_to_tidal.services import ytmusic_sync_service as svc

    def _flaky_search(*args, **kwargs):
        kwargs.get("telemetry").search_errors = 1
        return []

    mocker.patch.object(
        svc, "search_tidal_candidates", side_effect=_flaky_search
    )
    fc = MatchFailureDatabase(str(tmp_path / "f.db"))

    record, is_matched = svc._process_one_track(
        {
            "videoId": "yt1",
            "title": "Song",
            "artists": [{"name": "A"}],
            "duration_seconds": 180,
        },
        tidal_session=None,
        skip_junk=False,
        failure_cache=fc,
    )
    assert is_matched is False
    assert record["reason"] == "tidal-unavailable"
    assert fc.has_match_failure("yt1") is False


def test_process_one_track_treats_exhausted_429_as_tidal_unavailable(
    mocker, tmp_path
):
    from tidalapi.exceptions import TooManyRequests

    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase
    from spotify_to_tidal.services import ytmusic_sync_service as svc

    mocker.patch.object(
        svc,
        "search_tidal_candidates",
        side_effect=TooManyRequests(retry_after=30),
    )
    failure_cache = MatchFailureDatabase(str(tmp_path / "f.db"))

    record, is_matched = svc._process_one_track(
        {
            "videoId": "yt1",
            "title": "Song",
            "artists": [{"name": "A"}],
            "duration_seconds": 180,
        },
        tidal_session=None,
        skip_junk=False,
        failure_cache=failure_cache,
    )

    assert is_matched is False
    assert record["reason"] == "tidal-unavailable"
    assert failure_cache.has_match_failure("yt1") is False
