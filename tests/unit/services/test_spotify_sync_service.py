"""Tests for the Spotify → Tidal sync service helpers."""

import json
from types import SimpleNamespace

from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackMatchingEngine,
)
from spotify_to_tidal.infrastructure.cache import TrackMatchCache
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)
from spotify_to_tidal.services.spotify_sync_service import (
    get_new_spotify_tracks,
    get_tracks_for_new_tidal_playlist,
    pick_tidal_playlist_for_spotify_playlist,
    sync_favorites_wrapper,
    sync_playlists_wrapper,
)


def _tidal_shadow_runner(*tracks):
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", list(tracks))}
        ),
        collector,
    )
    return runner, collector


def _failure_cache_stub(known: set | None = None):
    known = known or set()

    class _Stub:
        def has_match_failure(self, track_id: str) -> bool:
            return track_id in known

    return _Stub()


def test_get_new_spotify_tracks_filters_known_and_failures():
    tracks = [
        {"id": "a"},
        {"id": "b"},
        {"id": "c"},
        {"id": ""},   # skipped: missing id
    ]
    cache = TrackMatchCache()
    cache.insert(("a", 100))  # already known
    failure = _failure_cache_stub({"b"})  # known failure

    result = get_new_spotify_tracks(tracks, cache, failure)
    assert [t["id"] for t in result] == ["c"]


def test_get_tracks_for_new_tidal_playlist_dedups():
    cache = TrackMatchCache()
    cache.insert(("a", 100))
    cache.insert(("b", 200))
    cache.insert(("c", 100))  # collision → dropped

    tracks = [
        {"id": "a", "name": "A", "artists": [{"name": "Ar"}]},
        {"id": "b", "name": "B", "artists": [{"name": "Br"}]},
        {"id": "c", "name": "C", "artists": [{"name": "Cr"}]},
    ]
    out = get_tracks_for_new_tidal_playlist(tracks, cache)
    assert out == [100, 200]


def test_pick_tidal_playlist_for_spotify_playlist_match():
    sp_playlist = {"name": "Existing"}
    tidal_playlists = {"Existing": SimpleNamespace(name="Existing")}
    sp, td = pick_tidal_playlist_for_spotify_playlist(sp_playlist, tidal_playlists)
    assert sp is sp_playlist
    assert td.name == "Existing"


def test_pick_tidal_playlist_for_spotify_playlist_no_match():
    sp_playlist = {"name": "New"}
    tidal_playlists = {"Other": SimpleNamespace(name="Other")}
    sp, td = pick_tidal_playlist_for_spotify_playlist(sp_playlist, tidal_playlists)
    assert sp is sp_playlist
    assert td is None


# --- T-08: sync wrappers return stats dicts (matched/total/not_found) --------

def _make_tidal_session(mocker):
    tidal_session = mocker.Mock()
    tidal_session.user.favorites.add_track = mocker.Mock()
    return tidal_session


def _patch_favorites_pipeline(mocker, tracks, existing):
    """Mock every collaborator of ``sync_favorites`` so only the stats
    counting and the wrapper return value stay real."""

    async def _fake_fetch(*a, **k):
        return tracks

    async def _fake_favorites(*a, **k):
        return existing

    async def _fake_search(*a, **k):
        return None

    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.fetch_favorite_tracks",
        new=_fake_fetch,
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.get_all_favorites",
        new=_fake_favorites,
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.populate_track_match_cache"
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.search_new_tracks_on_tidal",
        new=_fake_search,
    )


def test_sync_favorites_wrapper_returns_stats(mocker):
    """T-08: the favorites wrapper returns {total, matched, not_found} and the
    newly matched tracks are added to Tidal favorites."""
    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    track_cache.insert(("s2", 200))
    _patch_favorites_pipeline(
        mocker,
        tracks=[{"id": "s1"}, {"id": "s2"}, {"id": "s3"}],
        existing=[],
    )
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(max_concurrency=1, rate_limit=10),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 3, "matched": 2, "not_found": 1}
    assert tidal.user.favorites.add_track.call_count == 2


def test_sync_favorites_wrapper_counts_existing_matches(mocker):
    """T-08 triangulation: tracks already on Tidal still count as matched but
    are not added again (different code path: new_ids empty)."""
    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    track_cache.insert(("s2", 200))
    _patch_favorites_pipeline(
        mocker,
        tracks=[{"id": "s1"}, {"id": "s2"}, {"id": "s3"}],
        existing=[SimpleNamespace(id=100), SimpleNamespace(id=200)],
    )
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 3, "matched": 2, "not_found": 1}
    tidal.user.favorites.add_track.assert_not_called()


def test_sync_favorites_wrapper_shadows_cached_match_without_changing_legacy_write(
    mocker,
):
    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    spotify_track = {
        "id": "s1",
        "name": "Golden Hour",
        "artists": [{"name": "North Harbor"}],
        "duration_ms": 201_000,
    }
    _patch_favorites_pipeline(mocker, tracks=[spotify_track], existing=[])
    tidal = _make_tidal_session(mocker)
    runner, collector = _tidal_shadow_runner(
        CatalogTrack(
            provider="tidal",
            native_id="200",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(max_concurrency=1, rate_limit=10),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
        shadow_runner=runner,
    )

    comparison = collector.snapshot().comparisons[0]
    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    tidal.user.favorites.add_track.assert_called_once_with(100)
    assert comparison.legacy_target_id == "100"
    assert comparison.v2_target_id == "200"
    assert comparison.disagreement == "candidate_disagreement"


def test_sync_favorites_wrapper_isolates_shadow_failure_from_legacy_write(mocker):
    class _BrokenEngine:
        async def find_match(self, _source_track, _target_provider):
            raise RuntimeError("shadow failure")

    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    _patch_favorites_pipeline(
        mocker,
        tracks=[
            {
                "id": "s1",
                "name": "Golden Hour",
                "artists": [{"name": "North Harbor"}],
                "duration_ms": 201_000,
            }
        ],
        existing=[],
    )
    tidal = _make_tidal_session(mocker)
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(_BrokenEngine(), collector)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(max_concurrency=1, rate_limit=10),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
        shadow_runner=runner,
    )

    comparison = collector.snapshot().comparisons[0]
    assert stats == {"total": 1, "matched": 1, "not_found": 0}
    assert track_cache.get("s1") == 100
    tidal.user.favorites.add_track.assert_called_once_with(100)
    assert comparison.legacy_target_id == "100"
    assert comparison.v2_status == "error"
    assert comparison.disagreement == "shadow_error"


def test_sync_favorites_wrapper_empty_playlist(mocker):
    """T-08 edge case: no favorite tracks → zeroed stats, no Tidal work."""
    track_cache = TrackMatchCache()
    _patch_favorites_pipeline(mocker, tracks=[], existing=[])
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 0, "matched": 0, "not_found": 0}
    tidal.user.favorites.add_track.assert_not_called()


def test_sync_playlists_wrapper_aggregates_stats(mocker):
    """T-08: the playlists wrapper sums per-playlist stats across pairs."""
    async def _fake_sync_playlist(
        session_s, session_t, sp, td, config, track_cache, failure_cache
    ):
        if sp["name"] == "A":
            return {"total": 10, "matched": 9, "not_found": 1}
        return {"total": 5, "matched": 5, "not_found": 0}

    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.sync_playlist",
        new=_fake_sync_playlist,
    )

    stats = sync_playlists_wrapper(
        mocker.Mock(),
        mocker.Mock(),
        [({"name": "A"}, None), ({"name": "B"}, None)],
        SimpleNamespace(),
        track_cache=TrackMatchCache(),
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 15, "matched": 14, "not_found": 1}


def test_sync_playlists_wrapper_shadows_cached_failure_without_changing_legacy_result(
    mocker, tmp_path
):
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase
    from spotify_to_tidal.services import spotify_sync_service as svc

    spotify_track = {
        "id": "s1",
        "name": "Golden Hour",
        "artists": [{"name": "North Harbor"}],
        "duration_ms": 201_000,
    }

    async def _fetch(*_args, **_kwargs):
        return [spotify_track]

    async def _load(*_args, **_kwargs):
        return mocker.Mock(), []

    mocker.patch.object(svc, "fetch_playlist_tracks", new=_fetch)
    mocker.patch.object(svc, "load_or_create_playlist", new=_load)
    rewrite = mocker.patch.object(svc, "rewrite_playlist_contents")
    legacy_search = mocker.patch.object(svc, "tidal_search")
    failure_cache = MatchFailureDatabase(str(tmp_path / "failures.db"))
    failure_cache.cache_match_failure("s1")
    runner, collector = _tidal_shadow_runner(
        CatalogTrack(
            provider="tidal",
            native_id="200",
            title="Golden Hour",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
    )

    stats = sync_playlists_wrapper(
        mocker.Mock(),
        mocker.Mock(),
        [({"name": "Source", "description": "", "tracks": {"total": 1}}, None)],
        SimpleNamespace(max_concurrency=2, rate_limit=10),
        track_cache=TrackMatchCache(),
        failure_cache=failure_cache,
        shadow_runner=runner,
    )

    comparison = collector.snapshot().comparisons[0]
    assert stats == {"total": 1, "matched": 0, "not_found": 1}
    assert failure_cache.has_match_failure("s1")
    legacy_search.assert_not_called()
    rewrite.assert_awaited_once_with(mocker.ANY, [], [])
    assert comparison.legacy_status == "not_found"
    assert comparison.v2_target_id == "200"
    assert comparison.disagreement == "legacy_not_found_v2_match"


def test_search_new_tracks_treats_exhausted_search_as_not_found(mocker, tmp_path):
    """A track whose search retries are exhausted must not abort the batch."""
    import asyncio

    from spotify_to_tidal.config import AppConfig
    from spotify_to_tidal.infrastructure.cache import (
        MatchFailureDatabase,
        TrackMatchCache,
    )
    from spotify_to_tidal.services import spotify_sync_service as svc

    async def _boom(*args, **kwargs):
        raise RuntimeError("network dead")

    mocker.patch.object(svc, "repeat_on_request_error", new=_boom)
    mocker.patch.object(svc, "tidal_search", new=_boom)
    # Keep the not-found log out of the repo root (it would append to
    # "songs not found.txt" in the CWD).
    mocker.patch.object(svc, "write_simple_not_found_log")

    fc = MatchFailureDatabase(str(tmp_path / "f.db"))
    tc = TrackMatchCache()
    # max_concurrency / rate_limit are read-only properties backed by the
    # config dict, so set them via the constructor.
    config = AppConfig({"max_concurrency": 1, "rate_limit": 10})

    tracks = [{"id": "t1", "name": "Song", "artists": [{"name": "A"}]}]
    asyncio.run(
        svc.search_new_tracks_on_tidal(None, tracks, "pl", config, tc, fc)
    )
    assert tc.get("t1") is None


def test_sync_all_playlists_isolates_failed_playlist(mocker):
    """A playlist that hard-fails must not cancel its siblings (batch isolation)."""
    import asyncio

    from spotify_to_tidal.services import spotify_sync_service as svc

    async def _fake(spotify_session, tidal_session, sp, td, config, track_cache, failure_cache):
        if sp.get("id") == "bad":
            raise RuntimeError("network dead")
        return {"total": 2, "matched": 1, "not_found": 1}

    mocker.patch.object(svc, "sync_playlist", new=_fake)

    stats = asyncio.run(
        svc._sync_all_playlists(
            None, None,
            [({"id": "good"}, None), ({"id": "bad"}, None)],
            None, None, None,
        )
    )

    assert stats == {"total": 2, "matched": 1, "not_found": 1}


# --- PROGRESS: progreso en vivo a stderr (contrato de la app de escritorio) ---
def test_sync_playlists_wrapper_emits_progress_per_playlist(mocker, capsys):
    """_sync_all_playlists streams PROGRESS after each finished playlist
    (accumulated matched over the estimated total of the batch)."""
    import asyncio

    from spotify_to_tidal.services import spotify_sync_service as svc

    async def _fake(spotify_session, tidal_session, sp, td, config, track_cache, failure_cache):
        return {"total": 10, "matched": 8, "not_found": 2}

    mocker.patch.object(svc, "sync_playlist", new=_fake)

    asyncio.run(
        svc._sync_all_playlists(
            None, None,
            [({"name": "A", "tracks": {"total": 10}}, None)],
            None, None, None,
        )
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 8 10 2"]


def test_sync_playlists_wrapper_emits_progress_accumulated(mocker, capsys):
    """With several playlists the PROGRESS lines accumulate matched/not_found
    against the batch-wide estimated total (completion order is not fixed)."""
    import asyncio

    from spotify_to_tidal.services import spotify_sync_service as svc

    async def _fake(spotify_session, tidal_session, sp, td, config, track_cache, failure_cache):
        if sp["name"] == "A":
            return {"total": 10, "matched": 8, "not_found": 2}
        return {"total": 5, "matched": 5, "not_found": 0}

    mocker.patch.object(svc, "sync_playlist", new=_fake)

    asyncio.run(
        svc._sync_all_playlists(
            None, None,
            [
                ({"name": "A", "tracks": {"total": 10}}, None),
                ({"name": "B", "tracks": {"total": 5}}, None),
            ],
            None, None, None,
        )
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert sorted(progress) == sorted(
        ["PROGRESS 8 15 2", "PROGRESS 13 15 2"]
    )


def test_search_new_tracks_streams_progress_with_callback(mocker, capsys, tmp_path):
    """search_new_tracks_on_tidal reports PROGRESS every 5 tracks when a
    progress callback is wired (used by the favorites path)."""
    import asyncio
    from types import SimpleNamespace as _SN

    from spotify_to_tidal.config import AppConfig
    from spotify_to_tidal.infrastructure.cache import (
        MatchFailureDatabase,
        TrackMatchCache,
    )
    from spotify_to_tidal.services import spotify_sync_service as svc
    from spotify_to_tidal.services import tidal_destination as destination

    async def _found(*args, **kwargs):
        return _SN(id=999)

    mocker.patch.object(svc, "repeat_on_request_error", new=_found)
    mocker.patch.object(svc, "write_simple_not_found_log")

    fc = MatchFailureDatabase(str(tmp_path / "p.db"))
    tc = TrackMatchCache()
    config = AppConfig({"max_concurrency": 1, "rate_limit": 10})
    tracks = [
        {"id": f"t{i}", "name": f"Song {i}", "artists": [{"name": "A"}]}
        for i in range(12)
    ]

    asyncio.run(
        svc.search_new_tracks_on_tidal(
            None, tracks, "pl", config, tc, fc,
            progress_cb=lambda done, total: destination.emit_progress(done, total, 0),
        )
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 5 12 0", "PROGRESS 10 12 0", "PROGRESS 12 12 0"]


def test_sync_favorites_add_loop_emits_progress_every_10(mocker, capsys):
    """The favorites add loop streams PROGRESS every 10 tracks (and at the
    end), matching the Tidal→Tidal contract."""
    from spotify_to_tidal.infrastructure.cache import TrackMatchCache
    from spotify_to_tidal.services import spotify_sync_service as svc

    track_cache = TrackMatchCache()
    tracks = []
    for i in range(1, 13):
        track_cache.insert((f"s{i}", 100 + i))
        tracks.append({"id": f"s{i}"})
    _patch_favorites_pipeline(mocker, tracks=tracks, existing=[])
    tidal = _make_tidal_session(mocker)

    svc.sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(max_concurrency=1, rate_limit=10),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 10 12 0", "PROGRESS 12 12 0"]
