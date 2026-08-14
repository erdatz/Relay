"""Tests for the "to YT Music" sync service (Tidal → YT, Spotify → YT).

The destination requires a manual ytmusicapi session — a read-only
YouTube Data session must fail fast with a clear error.
"""

import asyncio
from types import SimpleNamespace

import pytest

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.providers.ytmusic.destination import YtMusicWriteError
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)
from spotify_to_tidal.services.ytmusic_destination_sync_service import (
    sync_to_ytmusic,
    sync_to_ytmusic_wrapper,
)


def _spotify_track(tid, name, artists=("Artist",)):
    return {
        "id": tid,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "duration_ms": 200000,
        "external_ids": {},
    }


def _tidal_track(tid, name, artists=("Artist",)):
    return SimpleNamespace(
        id=tid, name=name, artists=[SimpleNamespace(name=a) for a in artists],
        duration=200.0, isrc=None,
    )


def _yt_candidate(video_id, title, artists=("Artist",), duration_seconds=200):
    return {
        "videoId": video_id,
        "title": title,
        "artists": [{"name": a} for a in artists],
        "duration_seconds": duration_seconds,
    }


class _ReadOnlySession:
    """Duck-typed stand-in for the official YouTube Data session."""

    def search(self, *a, **k):
        raise AssertionError("read-only session must not search")


def _patch_providers(mocker):
    # Los fetchs y el search se configuran por test (return_value/side_effect);
    # este helper NO debe pisarlos.
    mocker.patch("spotify_to_tidal.services.ytmusic_destination_sync_service.write_not_found_txt")


def _manual_yt(mocker):
    yt = mocker.Mock()
    yt.get_library_playlists.return_value = []
    yt.create_playlist.return_value = "yt-pl-new"
    yt.get_playlist.return_value = {"tracks": []}
    return yt


class TestSpotifyToYtmusic:
    def test_liked_source_matches_and_adds_to_new_playlist(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.fetch_favorite_tracks",
            return_value=[_spotify_track("sp1", "Song One")],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            return_value=[_yt_candidate("v1", "Song One")],
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )

        stats = sync_to_ytmusic_wrapper(
            "spotify",
            mocker.Mock(),
            yt,
            "Liked Songs",
            "Destino",
            failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
            match_cache=TrackMatchCache(),
        )

        assert stats["matched"] == 1
        assert stats["not_found"] == 0
        yt.add_playlist_items.assert_called_once_with("yt-pl-new", ["v1"])

    def test_read_only_destination_session_fails_fast(self, mocker):
        _patch_providers(mocker)
        with pytest.raises(YtMusicWriteError):
            sync_to_ytmusic_wrapper(
                "spotify", mocker.Mock(), _ReadOnlySession(), "X", "Destino"
            )

    def test_unmatched_track_goes_to_not_found(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.fetch_favorite_tracks",
            return_value=[_spotify_track("sp1", "Song One")],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            return_value=[_yt_candidate("v1", "Something Else")],
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        writer = mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.write_not_found_txt"
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )
        failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))

        stats = sync_to_ytmusic_wrapper(
            "spotify", mocker.Mock(), yt, "Liked Songs", "Destino", failure_cache=failure_db
        )

        assert stats["matched"] == 0
        assert stats["not_found"] == 1
        assert writer.call_args.args[0] == [
            {"source_id": "sp1", "source_artists": ["Artist"], "source_title": "Song One"}
        ]
        assert failure_db.has_match_failure("sp1")

    def test_cached_legacy_failure_is_shadowed_without_becoming_a_match(
        self, mocker, tmp_path
    ):
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.fetch_favorite_tracks",
            return_value=[_spotify_track("sp1", "Golden Hour", ("North Harbor",))],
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
        failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
        failure_db.cache_match_failure("sp1")
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "ytmusic": InMemoryCatalogAdapter(
                        "ytmusic",
                        [
                            CatalogTrack(
                                provider="ytmusic",
                                native_id="youtube-v2",
                                title="Golden Hour",
                                artists=("North Harbor",),
                                duration_ms=200_000,
                            )
                        ],
                    )
                }
            ),
            collector,
        )

        stats = sync_to_ytmusic_wrapper(
            "spotify",
            mocker.Mock(),
            yt,
            "Liked Songs",
            "Destino",
            failure_cache=failure_db,
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 0, "matched": 0, "not_found": 1}
        assert failure_db.has_match_failure("sp1")
        legacy_search.assert_not_called()
        yt.add_playlist_items.assert_not_called()
        assert comparison.legacy_status == "not_found"
        assert comparison.v2_status == "matched"
        assert comparison.disagreement == "legacy_not_found_v2_match"

    def test_cached_legacy_match_is_shadowed_with_canonical_spotify_metadata(
        self, mocker
    ):
        source_track = _spotify_track("sp1", "Golden Hour", ("North Harbor",))
        source_track.update(
            {
                "version": "Acoustic",
                "album": {"name": "Signals", "release_date": "2024-03-01"},
                "track_number": 3,
            }
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.fetch_favorite_tracks",
            return_value=[source_track],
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
        match_cache = TrackMatchCache()
        match_cache.insert(("sp1", "youtube-legacy"))
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "ytmusic": InMemoryCatalogAdapter(
                        "ytmusic",
                        [
                            CatalogTrack(
                                provider="ytmusic",
                                native_id="youtube-v2",
                                title="Golden Hour",
                                artists=("North Harbor",),
                                duration_ms=200_000,
                                version="Acoustic",
                                album="Signals",
                                track_number=3,
                                year=2024,
                                metadata_quality="high",
                            )
                        ],
                    )
                }
            ),
            collector,
        )

        stats = sync_to_ytmusic_wrapper(
            "spotify",
            mocker.Mock(),
            yt,
            "Liked Songs",
            "Destino",
            match_cache=match_cache,
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 1, "matched": 1, "not_found": 0}
        legacy_search.assert_not_called()
        yt.add_playlist_items.assert_called_once_with(
            "yt-pl-new", ["youtube-legacy"]
        )
        assert comparison.legacy_target_id == "youtube-legacy"
        assert comparison.source_track.version == "Acoustic"
        assert comparison.source_track.album == "Signals"
        assert comparison.source_track.track_number == 3
        assert comparison.source_track.year == 2024
        assert comparison.source_track.metadata_quality == "high"


class TestTidalToYtmusic:
    def test_favorites_source_matches(self, mocker, tmp_path):
        source = mocker.Mock()
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_favorites",
            return_value=[_tidal_track(7, "Song One")],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            return_value=[_yt_candidate("v1", "Song One")],
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )

        stats = sync_to_ytmusic_wrapper(
            "tidal", source, yt, "Favorites / Tracks", "Destino"
        )

        assert stats["matched"] == 1
        yt.add_playlist_items.assert_called_once_with("yt-pl-new", ["v1"])

    def test_named_playlist_source(self, mocker, tmp_path):
        source = mocker.Mock()
        source_playlist = SimpleNamespace(name="Chill")
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlists",
            return_value=[source_playlist],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_playlist_tracks",
            return_value=[_tidal_track(7, "Song One")],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            return_value=[_yt_candidate("v1", "Song One")],
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )

        stats = sync_to_ytmusic_wrapper("tidal", source, yt, "Chill", "Destino")

        assert stats["matched"] == 1

    def test_videos_already_in_playlist_are_skipped(self, mocker, tmp_path):
        source = mocker.Mock()
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_favorites",
            return_value=[_tidal_track(1, "Song One"), _tidal_track(2, "Song Two")],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            side_effect=lambda yt, query, limit=5: (
                [_yt_candidate("v1", "Song One")]
                if "Song One" in query
                else [_yt_candidate("v2", "Song Two")]
            ),
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.playlist_track_video_ids",
            return_value={"v1"},
        )

        stats = sync_to_ytmusic_wrapper("tidal", source, yt, "Favorites / Tracks", "Destino")

        assert stats["total"] == 1
        assert stats["matched"] == 1
        assert yt.add_playlist_items.call_args.args[1] == ["v2"]

    def test_shadow_preserves_tidal_version_without_overriding_legacy(
        self, mocker
    ):
        source = mocker.Mock()
        source_track = SimpleNamespace(
            id=7,
            name="Golden Hour",
            artists=[SimpleNamespace(name="North Harbor")],
            duration=201.0,
            isrc=None,
            version="Live",
            album=SimpleNamespace(name="Signals", release_date="2024-03-01"),
            track_num=1,
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.get_all_favorites",
            return_value=[source_track],
        )
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
            return_value=[
                _yt_candidate("youtube-legacy", "Golden Hour", ("North Harbor",), 201)
            ],
        )
        yt = _manual_yt(mocker)
        _patch_providers(mocker)
        mocker.patch(
            "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
            return_value="yt-pl-new",
        )
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "ytmusic": InMemoryCatalogAdapter(
                        "ytmusic",
                        [
                            CatalogTrack(
                                provider="ytmusic",
                                native_id="youtube-v2-studio",
                                title="Golden Hour",
                                artists=("North Harbor",),
                                duration_ms=201_000,
                            )
                        ],
                    )
                }
            ),
            collector,
        )

        stats = sync_to_ytmusic_wrapper(
            "tidal",
            source,
            yt,
            "Favorites / Tracks",
            "Destino",
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 1, "matched": 1, "not_found": 0}
        assert comparison.v2_status == "not_found"
        assert comparison.disagreement == "legacy_match_v2_not_found"
        assert comparison.source_track.version == "Live"
        assert comparison.source_track.album == "Signals"
        assert comparison.source_track.track_number == 1
        assert comparison.source_track.year == 2024
        assert comparison.source_track.metadata_quality == "high"
        yt.add_playlist_items.assert_called_once_with(
            "yt-pl-new", ["youtube-legacy"]
        )


def test_async_api_isolates_shadow_errors_from_the_legacy_result(mocker):
    class BrokenYtMusicCatalog:
        provider = "ytmusic"
        capabilities = CatalogCapabilities()

        async def search(self, _intent):
            raise RuntimeError("shadow catalog exploded")

    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.fetch_favorite_tracks",
        return_value=[_spotify_track("sp1", "Golden Hour", ("North Harbor",))],
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.search_ytmusic_songs",
        return_value=[
            _yt_candidate("youtube-legacy", "Golden Hour", ("North Harbor",), 200)
        ],
    )
    yt = _manual_yt(mocker)
    _patch_providers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_destination_sync_service.find_or_create_playlist_by_name",
        return_value="yt-pl-new",
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine({"ytmusic": BrokenYtMusicCatalog()}), collector
    )

    stats = asyncio.run(
        sync_to_ytmusic(
            "spotify",
            mocker.Mock(),
            yt,
            "Liked Songs",
            "Destino",
            shadow_runner=runner,
        )
    )

    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    assert collector.snapshot().comparisons[0].v2_status == "error"
    yt.add_playlist_items.assert_called_once_with("yt-pl-new", ["youtube-legacy"])
