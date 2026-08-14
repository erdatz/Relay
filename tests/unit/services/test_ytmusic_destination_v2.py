"""Phase 5: authoritative v2 matching in the to-YT-Music service."""

from types import SimpleNamespace

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.services.matcher_activation import V2MatchAuthority
from spotify_to_tidal.services.ytmusic_destination_sync_service import (
    sync_to_ytmusic_wrapper,
)

from .test_ytmusic_destination_sync_service import (
    _manual_yt,
    _patch_providers,
    _tidal_track,
)


def _v2_authority(*tracks):
    return V2MatchAuthority(
        TrackMatchingEngine(
            {
                "ytmusic": InMemoryCatalogAdapter(
                    "ytmusic",
                    list(tracks),
                    capabilities=CatalogCapabilities(supports_isrc_search=True),
                )
            }
        )
    )


def test_v2_mode_writes_the_v2_selected_video_id(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlists",
        return_value=[SimpleNamespace(name="PL1")],
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlist_tracks",
        return_value=[_tidal_track(1, "Golden Hour", ("North Harbor",))],
    )
    legacy_search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs"
    )
    yt = _manual_yt(mocker)
    _patch_providers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
        return_value="yt-pl-new",
    )
    authority = _v2_authority(
        CatalogTrack(
            provider="ytmusic",
            native_id="yt-v2",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )
    match_cache = TrackMatchCache()

    stats = sync_to_ytmusic_wrapper(
        "tidal",
        mocker.Mock(),
        yt,
        "PL1",
        "Destino",
        failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
        match_cache=match_cache,
        authority=authority,
    )

    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    legacy_search.assert_not_called()
    yt.add_playlist_items.assert_called_once_with("yt-pl-new", ["yt-v2"])
    assert match_cache.get("1") == "yt-v2"


def test_v2_mode_not_found_never_touches_legacy_failure_cache(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlists",
        return_value=[SimpleNamespace(name="PL1")],
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlist_tracks",
        return_value=[_tidal_track(1, "Lost Track", ("Unknown",))],
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs"
    )
    yt = _manual_yt(mocker)
    _patch_providers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
        return_value="yt-pl-new",
    )
    authority = _v2_authority()
    failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
    failure_db.bulk_load_active()

    stats = sync_to_ytmusic_wrapper(
        "tidal",
        mocker.Mock(),
        yt,
        "PL1",
        "Destino",
        failure_cache=failure_db,
        authority=authority,
    )

    assert stats == {"total": 0, "matched": 0, "not_found": 1}
    assert not failure_db.has_match_failure("v1")
