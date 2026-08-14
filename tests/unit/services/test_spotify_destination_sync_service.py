"""Tests for the "to Spotify" sync service (Tidal → Spotify, YT → Spotify).

The service matches source tracks against Spotify search candidates with
the generic matcher, then appends the matches to a destination playlist
(created or reused by name).
"""

import asyncio

from spotify_to_tidal.domain.matching.track_tokens import from_spotify
from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase, TrackMatchCache
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)
from spotify_to_tidal.services.spotify_destination_sync_service import (
    sync_to_spotify,
    sync_to_spotify_wrapper,
)


def _spotify_track(tid, name, artists=("Artist",), isrc=None, duration_ms=200000):
    return {
        "id": tid,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "duration_ms": duration_ms,
        "external_ids": {"isrc": isrc} if isrc else {},
    }


def _yt_track(video_id, title, artists=("Artist",), duration_seconds=200):
    return {
        "videoId": video_id,
        "title": title,
        "artists": [{"name": a} for a in artists],
        "duration_seconds": duration_seconds,
    }


def _patch_providers(mocker, target=None):
    # search_spotify_tracks NO se parchea aquí: cada test configura su propio
    # return_value/side_effect, y este helper no debe pisarlo.
    mocker.patch("spotify_to_tidal.services.spotify_destination_sync_service.fetch_user_playlists")
    mocker.patch("spotify_to_tidal.services.spotify_destination_sync_service.write_not_found_txt")
    if target is None:
        target = mocker.Mock()
        target.me.return_value = {"id": "target-user"}
        target.user_playlist_create.return_value = {"id": "dest-pl", "name": "Destino"}
        target.playlist_tracks.return_value = {"items": [], "next": None}
    return target


class TestYtmusicToSpotify:
    def test_matches_by_isrc_and_adds_to_created_playlist(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Song One")],
        )
        search = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            return_value=[_spotify_track("sp1", "Song One", isrc="USABC1234567")],
        )
        target = _patch_providers(mocker)

        stats = sync_to_spotify_wrapper(
            "ytmusic",
            mocker.Mock(),
            target,
            "PL1",
            "Destino",
            failure_cache=MatchFailureDatabase(str(tmp_path / "f.db")),
            match_cache=TrackMatchCache(),
        )

        # El candidato Spotify comparte ISRC con la fuente YT (fast path).
        assert stats["matched"] == 1
        assert stats["total"] == 1
        assert stats["not_found"] == 0
        assert target.user_playlist_create.call_args.args[1] == "Destino"
        sent = [tid for call in target.user_playlist_add_tracks.call_args_list for tid in call.args[1]]
        assert sent == ["sp1"]
        # Se buscó al menos una vez.
        assert search.call_count >= 1

    def test_unmatched_track_lands_in_not_found_and_failure_cache(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Song One")],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            return_value=[_spotify_track("sp1", "Totally Different")],
        )
        target = _patch_providers(mocker)
        writer = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.write_not_found_txt"
        )
        failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
        failure_db.bulk_load_active()

        stats = sync_to_spotify_wrapper(
            "ytmusic", mocker.Mock(), target, "PL1", "Destino", failure_cache=failure_db
        )

        assert stats["matched"] == 0
        assert stats["not_found"] == 1
        assert writer.call_args.args[0] == [
            {"source_id": "v1", "source_artists": ["Artist"], "source_title": "Song One"}
        ]
        assert failure_db.has_match_failure("v1")

    def test_cached_failure_skips_search(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Song One")],
        )
        search = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
        )
        target = _patch_providers(mocker)
        failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
        failure_db.cache_match_failure("v1")

        stats = sync_to_spotify_wrapper(
            "ytmusic", mocker.Mock(), target, "PL1", "Destino", failure_cache=failure_db
        )

        assert stats["not_found"] == 1
        search.assert_not_called()

    def test_cached_legacy_failure_is_shadowed_without_becoming_a_match(
        self, mocker, tmp_path
    ):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
        )
        legacy_search = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
        )
        target = _patch_providers(mocker)
        failure_db = MatchFailureDatabase(str(tmp_path / "f.db"))
        failure_db.cache_match_failure("v1")
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "spotify": InMemoryCatalogAdapter(
                        "spotify",
                        [
                            CatalogTrack(
                                provider="spotify",
                                native_id="spotify-v2",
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

        stats = sync_to_spotify_wrapper(
            "ytmusic",
            mocker.Mock(),
            target,
            "PL1",
            "Destino",
            failure_cache=failure_db,
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 0, "matched": 0, "not_found": 1}
        assert failure_db.has_match_failure("v1")
        legacy_search.assert_not_called()
        target.user_playlist_add_tracks.assert_not_called()
        assert comparison.legacy_status == "not_found"
        assert comparison.v2_status == "matched"
        assert comparison.disagreement == "legacy_not_found_v2_match"

    def test_cached_match_skips_search_and_adds(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Song One")],
        )
        search = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
        )
        target = _patch_providers(mocker)
        match_cache = TrackMatchCache()
        match_cache.insert(("v1", "sp-cached"))

        stats = sync_to_spotify_wrapper(
            "ytmusic", mocker.Mock(), target, "PL1", "Destino", match_cache=match_cache
        )

        assert stats["matched"] == 1
        search.assert_not_called()
        sent = [tid for call in target.user_playlist_add_tracks.call_args_list for tid in call.args[1]]
        assert sent == ["sp-cached"]

    def test_cached_legacy_match_is_shadowed_without_changing_the_written_id(
        self, mocker
    ):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
        )
        legacy_search = mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks"
        )
        target = _patch_providers(mocker)
        match_cache = TrackMatchCache()
        match_cache.insert(("v1", "spotify-legacy"))
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "spotify": InMemoryCatalogAdapter(
                        "spotify",
                        [
                            CatalogTrack(
                                provider="spotify",
                                native_id="spotify-v2",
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

        stats = sync_to_spotify_wrapper(
            "ytmusic",
            mocker.Mock(),
            target,
            "PL1",
            "Destino",
            match_cache=match_cache,
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 1, "matched": 1, "not_found": 0}
        legacy_search.assert_not_called()
        assert comparison.disagreement == "candidate_disagreement"
        assert comparison.legacy_target_id == "spotify-legacy"
        assert comparison.v2_target_id == "spotify-v2"
        sent = [
            track_id
            for call in target.user_playlist_add_tracks.call_args_list
            for track_id in call.args[1]
        ]
        assert sent == ["spotify-legacy"]

    def test_tracks_already_in_destination_are_not_added_again(self, mocker, tmp_path):
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
            return_value=[_yt_track("v1", "Song One"), _yt_track("v2", "Song Two")],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            side_effect=lambda spotify, query, limit=5: (
                [_spotify_track("sp1", "Song One", isrc="X1")]
                if "Song One" in query
                else [_spotify_track("sp2", "Song Two", isrc="X2")]
            ),
        )
        target = _patch_providers(mocker)
        # sp1 ya está en la playlist destino.
        target.playlist_tracks.return_value = {
            "items": [{"track": {"id": "sp1"}}],
            "next": None,
        }

        stats = sync_to_spotify_wrapper(
            "ytmusic", mocker.Mock(), target, "PL1", "Destino"
        )

        assert stats["total"] == 1
        assert stats["matched"] == 1
        sent = [tid for call in target.user_playlist_add_tracks.call_args_list for tid in call.args[1]]
        assert sent == ["sp2"]


class TestTidalToSpotify:
    def test_favorites_source_uses_tidal_favorites(self, mocker, tmp_path):
        from types import SimpleNamespace

        source = mocker.Mock()
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_all_favorites",
            return_value=[
                SimpleNamespace(
                    id=5,
                    name="Song One",
                    artists=[SimpleNamespace(name="Artist")],
                    duration=200.0,
                    isrc="USABC1234567",
                )
            ],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            return_value=[_spotify_track("sp1", "Song One", isrc="USABC1234567")],
        )
        target = _patch_providers(mocker)

        stats = sync_to_spotify_wrapper(
            "tidal", source, target, "Favorites / Tracks", "Destino"
        )

        assert stats["matched"] == 1
        sent = [tid for call in target.user_playlist_add_tracks.call_args_list for tid in call.args[1]]
        assert sent == ["sp1"]

    def test_named_playlist_source_loads_by_name(self, mocker, tmp_path):
        from types import SimpleNamespace

        source = mocker.Mock()
        source_playlist = SimpleNamespace(name="Chill")
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_all_playlists",
            return_value=[source_playlist],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_all_playlist_tracks",
            return_value=[
                SimpleNamespace(
                    id=1,
                    name="Song One",
                    artists=[SimpleNamespace(name="Artist")],
                    duration=200.0,
                    isrc="USABC1234567",
                )
            ],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            return_value=[_spotify_track("sp1", "Song One", isrc="USABC1234567")],
        )
        target = _patch_providers(mocker)

        stats = sync_to_spotify_wrapper("tidal", source, target, "Chill", "Destino")

        assert stats["matched"] == 1

    def test_shadow_preserves_tidal_version_metadata_without_overriding_legacy(
        self, mocker
    ):
        from types import SimpleNamespace

        source = mocker.Mock()
        source_track = SimpleNamespace(
            id=5,
            name="Golden Hour",
            artists=[SimpleNamespace(name="North Harbor")],
            duration=201.0,
            isrc=None,
            version="Live",
            album=SimpleNamespace(name="Signals", release_date="2024"),
            track_num=1,
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.get_all_favorites",
            return_value=[source_track],
        )
        mocker.patch(
            "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
            return_value=[
                _spotify_track(
                    "spotify-legacy", "Golden Hour", ("North Harbor",), duration_ms=201_000
                )
            ],
        )
        target = _patch_providers(mocker)
        collector = ShadowComparisonCollector()
        runner = ShadowMatchRunner(
            TrackMatchingEngine(
                {
                    "spotify": InMemoryCatalogAdapter(
                        "spotify",
                        [
                            CatalogTrack(
                                provider="spotify",
                                native_id="spotify-v2-studio",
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

        stats = sync_to_spotify_wrapper(
            "tidal",
            source,
            target,
            "Favorites / Tracks",
            "Destino",
            shadow_runner=runner,
        )

        comparison = collector.snapshot().comparisons[0]
        assert stats == {"total": 1, "matched": 1, "not_found": 0}
        assert comparison.v2_status == "not_found"
        assert comparison.disagreement == "legacy_match_v2_not_found"
        assert comparison.decision is not None
        assert "version" in comparison.decision.alternatives[0].evidence.contradictions
        sent = [
            track_id
            for call in target.user_playlist_add_tracks.call_args_list
            for track_id in call.args[1]
        ]
        assert sent == ["spotify-legacy"]


def test_unknown_source_kind_raises(mocker):
    target = _patch_providers(mocker)
    try:
        sync_to_spotify_wrapper("mars", mocker.Mock(), target, "X", "Destino")
    except ValueError as exc:
        assert "source" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_async_api_isolates_shadow_errors_from_the_legacy_result(mocker):
    class BrokenSpotifyCatalog:
        provider = "spotify"
        capabilities = CatalogCapabilities()

        async def search(self, _intent):
            raise RuntimeError("shadow catalog exploded")

    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.get_playlist_tracks",
        return_value=[_yt_track("v1", "Golden Hour", ("North Harbor",), 201)],
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_destination_sync_service.search_spotify_tracks",
        return_value=[
            _spotify_track(
                "spotify-legacy", "Golden Hour", ("North Harbor",), duration_ms=201_000
            )
        ],
    )
    target = _patch_providers(mocker)
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine({"spotify": BrokenSpotifyCatalog()}), collector
    )

    stats = asyncio.run(
        sync_to_spotify(
            "ytmusic",
            mocker.Mock(),
            target,
            "PL1",
            "Destino",
            shadow_runner=runner,
        )
    )

    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    assert collector.snapshot().comparisons[0].v2_status == "error"
    sent = [
        track_id
        for call in target.user_playlist_add_tracks.call_args_list
        for track_id in call.args[1]
    ]
    assert sent == ["spotify-legacy"]
