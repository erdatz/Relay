"""Tests for the YT Music sync service (dedup logic)."""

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
    target_pl.tracks.return_value = [existing_track]
    tidal.user.playlists.return_value = [target_pl]

    mock_add = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.add_multiple_tracks_to_playlist"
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
