"""Phase 5: authoritative v2 matching in the Spotify→Tidal service."""

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.services.matcher_activation import V2MatchAuthority
from spotify_to_tidal.services.spotify_sync_service import sync_favorites_wrapper

from .test_spotify_sync_service import _make_tidal_session


def _spotify_track(tid, name, artists=("Artist",), duration_ms=200000):
    return {
        "id": tid,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "duration_ms": duration_ms,
        "external_ids": {},
    }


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


def _patch_pipeline(mocker, tracks, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.fetch_favorite_tracks",
        return_value=tracks,
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.get_all_favorites",
        return_value=[],
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.write_simple_not_found_log"
    )
    legacy_search = mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.tidal_search"
    )
    failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
    failure_db.bulk_load_active()
    return legacy_search, failure_db


def test_v2_mode_writes_v2_selected_id_to_favorites(mocker, tmp_path):
    legacy_search, failure_db = _patch_pipeline(
        mocker,
        [_spotify_track("s1", "Golden Hour", ("North Harbor",), 201000)],
        tmp_path,
    )
    tidal = _make_tidal_session(mocker)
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

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        mocker.Mock(max_concurrency=1, rate_limit=10),
        track_cache=track_cache,
        failure_cache=failure_db,
        authority=authority,
    )

    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    legacy_search.assert_not_called()
    assert track_cache.get("s1") == "tidal-v2"
    assert tidal.user.favorites.add_track.call_args.args[0] == "tidal-v2"


def test_v2_mode_not_found_never_writes_legacy_failure(mocker, tmp_path):
    _, failure_db = _patch_pipeline(
        mocker,
        [_spotify_track("s1", "Lost Track", ("Unknown",), 200000)],
        tmp_path,
    )
    tidal = _make_tidal_session(mocker)
    authority = _v2_authority()

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        mocker.Mock(max_concurrency=1, rate_limit=10),
        track_cache=TrackMatchCache(),
        failure_cache=failure_db,
        authority=authority,
    )

    assert stats == {"total": 1, "matched": 0, "not_found": 1}
    assert not failure_db.has_match_failure("s1")
    tidal.user.favorites.add_track.assert_not_called()
