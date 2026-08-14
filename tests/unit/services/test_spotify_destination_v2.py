"""Phase 5: authoritative v2 matching in the to-Spotify service.

In ``v2`` mode the decision comes from the TrackMatchingEngine and its
selected id is the one added to the destination; legacy caches are only
updated with positive facts, never with v2 negatives, so a rollback to
``legacy`` mode stays clean.
"""

from __future__ import annotations

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.services.matcher_activation import V2MatchAuthority
from spotify_to_tidal.services.spotify_destination_sync_service import (
    sync_to_spotify_wrapper,
)

from .test_spotify_destination_sync_service import (
    _patch_providers,
    _spotify_track,
    _yt_track,
)


def _v2_authority(*tracks):
    return V2MatchAuthority(
        TrackMatchingEngine(
            {
                "spotify": InMemoryCatalogAdapter(
                    "spotify",
                    list(tracks),
                    capabilities=CatalogCapabilities(supports_isrc_search=True),
                )
            }
        )
    )


def test_v2_mode_writes_the_v2_selected_id(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
    )
    legacy_search = mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
    )
    target = _patch_providers(mocker)
    authority = _v2_authority(
        CatalogTrack(
            provider="spotify",
            native_id="spotify-v2",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )
    match_cache = TrackMatchCache()

    stats = sync_to_spotify_wrapper(
        "ytmusic",
        mocker.Mock(),
        target,
        "PL1",
        "Destino",
        failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
        match_cache=match_cache,
        authority=authority,
    )

    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    legacy_search.assert_not_called()
    sent = [
        track_id
        for call in target.user_playlist_add_tracks.call_args_list
        for track_id in call.args[1]
    ]
    assert sent == ["spotify-v2"]
    assert match_cache.get("v1") == "spotify-v2"


def test_v2_mode_not_found_never_touches_legacy_failure_cache(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Lost Track", ("Unknown",), 200)],
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
    )
    target = _patch_providers(mocker)
    authority = _v2_authority()  # empty catalog -> not_found
    failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
    failure_db.bulk_load_active()

    stats = sync_to_spotify_wrapper(
        "ytmusic",
        mocker.Mock(),
        target,
        "PL1",
        "Destino",
        failure_cache=failure_db,
        authority=authority,
    )

    assert stats == {"total": 0, "matched": 0, "not_found": 1}
    target.user_playlist_add_tracks.assert_not_called()
    assert not failure_db.has_match_failure("v1")


def test_v2_match_clears_a_stale_legacy_failure(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
    )
    target = _patch_providers(mocker)
    authority = _v2_authority(
        CatalogTrack(
            provider="spotify",
            native_id="spotify-v2",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )
    failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
    failure_db.bulk_load_active()
    failure_db.cache_match_failure("v1")

    stats = sync_to_spotify_wrapper(
        "ytmusic",
        mocker.Mock(),
        target,
        "PL1",
        "Destino",
        failure_cache=failure_db,
        authority=authority,
    )

    assert stats["matched"] == 1
    assert not failure_db.has_match_failure("v1")


def test_v2_authority_error_degrades_to_not_found_without_aborting(mocker, tmp_path):
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
    )
    target = _patch_providers(mocker)

    class _BrokenAuthority:
        async def decide(self, _source_track, _target_provider):
            raise RuntimeError("v2 exploded")

    stats = sync_to_spotify_wrapper(
        "ytmusic",
        mocker.Mock(),
        target,
        "PL1",
        "Destino",
        failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
        authority=_BrokenAuthority(),  # type: ignore[arg-type]
    )

    assert stats == {"total": 0, "matched": 0, "not_found": 1}
    target.user_playlist_add_tracks.assert_not_called()
