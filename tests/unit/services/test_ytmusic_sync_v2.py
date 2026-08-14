"""Phase 5: authoritative v2 matching in the YouTube Music→Tidal service."""

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.services.matcher_activation import V2MatchAuthority
from spotify_to_tidal.services.ytmusic_sync_service import (
    sync_ytmusic_to_tidal_wrapper,
)


def _v2_authority(*tracks):
    return V2MatchAuthority(
        TrackMatchingEngine(
            {
                "tidal": InMemoryCatalogAdapter(
                    "tidal",
                    list(tracks),
                    capabilities=CatalogCapabilities(supports_isrc_search=True),
                )
            }
        )
    )


def _yt_track(video_id, title, artists=("Artist",), duration_seconds=200):
    return {
        "videoId": video_id,
        "title": title,
        "artists": [{"name": a} for a in artists],
        "duration_seconds": duration_seconds,
    }


def test_v2_mode_writes_v2_selected_tidal_id(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
    )
    legacy_search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates"
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.get_playlist_metadata",
        return_value={"name": "PL1"},
    )
    target = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.find_or_create_playlist",
        return_value=(target, []),
    )
    add_missing = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.add_missing_tracks",
        return_value=(1, 0, []),
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.write_match_csv"
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.write_not_found_txt"
    )
    authority = _v2_authority(
        CatalogTrack(
            provider="tidal",
            native_id="tidal-v2",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )
    track_cache = TrackMatchCache()

    matched, not_found, stats, _target = sync_ytmusic_to_tidal_wrapper(
        mocker.Mock(),
        mocker.Mock(),
        "PL1",
        output_dir="",
        track_cache=track_cache,
        failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
        authority=authority,
    )

    legacy_search.assert_not_called()
    assert [m["yt_id"] for m in matched] == ["v1"]
    assert matched[0]["tidal_id"] == "tidal-v2"
    assert not_found == []
    assert stats["matched"] == 1
    add_missing.assert_called_once()
    assert track_cache.get("v1") == "tidal-v2"
