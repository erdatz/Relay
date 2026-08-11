"""Tests for the parallel YT Music analyze pipeline."""

from types import SimpleNamespace
from unittest import mock

from spotify_to_tidal.services.ytmusic_sync_service import (
    analyze_ytmusic_against_tidal,
)


def _fake_yt_session(tracks):
    yt = mock.Mock()
    yt.get_playlist.return_value = {"title": "Test", "tracks": tracks, "trackCount": len(tracks)}
    yt.get_liked_songs.return_value = {"tracks": tracks, "trackCount": len(tracks)}
    return yt


def _td_hit(track_id=999, name="Tidal Hit", artist="Artist", duration=180):
    return SimpleNamespace(
        id=track_id, name=name,
        artist=SimpleNamespace(name=artist),
        artists=[SimpleNamespace(name=artist)],
        duration=duration, version="",
        share_url=f"https://tidal.com/track/{track_id}",
    )


def test_analyze_preserves_playlist_order_when_parallel(mocker):
    """Parallel workers complete out of order, but the output lists must
    still reflect the original playlist order."""
    yt_tracks = [
        {"videoId": f"vid{i}", "title": f"Track {i}",
         "artists": [{"name": "Artist"}], "duration_seconds": 180}
        for i in range(8)
    ]
    yt = _fake_yt_session(yt_tracks)

    # Track 3 matches; everything else not-found. Add a small variable
    # delay to force out-of-order completion.
    def fake_search(_session, yt_track, **_kwargs):
        import time as _time
        idx = int(yt_track["videoId"][3:])
        _time.sleep(0.001 * (8 - idx))  # later tracks finish first
        if idx == 3:
            return [(99.0, _td_hit(track_id=33))]
        return []

    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        side_effect=fake_search,
    )

    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir=""
    )
    assert stats["total"] == 8
    assert stats["matched"] == 1
    assert matched[0]["yt_id"] == "vid3"
    # Not-found must follow playlist order
    not_found_ids = [n["yt_id"] for n in not_found]
    assert not_found_ids == [f"vid{i}" for i in (0, 1, 2, 4, 5, 6, 7)]


def test_analyze_swallows_per_track_exceptions(mocker):
    """A single broken track must not abort the whole sync."""
    yt_tracks = [
        {"videoId": "ok", "title": "Good", "artists": [{"name": "A"}], "duration_seconds": 180},
        {"videoId": "bad", "title": "Bad", "artists": [{"name": "A"}], "duration_seconds": 180},
        {"videoId": "ok2", "title": "Good2", "artists": [{"name": "A"}], "duration_seconds": 180},
    ]
    yt = _fake_yt_session(yt_tracks)

    def fake_search(_session, yt_track, **_kwargs):
        if yt_track["videoId"] == "bad":
            raise RuntimeError("simulated crash")
        return []

    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        side_effect=fake_search,
    )
    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir="", max_workers=2
    )
    assert stats["total"] == 3
    assert stats["matched"] == 0
    assert stats["not_found"] == 3
    bad = next(n for n in not_found if n["yt_id"] == "bad")
    assert bad["reason"].startswith("error:")


def test_analyze_skips_junk_titles_without_search(mocker):
    yt_tracks = [
        {"videoId": "k1", "title": "Song (Karaoke Version)",
         "artists": [{"name": "A"}], "duration_seconds": 180},
    ]
    yt = _fake_yt_session(yt_tracks)
    search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates"
    )
    _, not_found, _ = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir=""
    )
    assert len(not_found) == 1
    assert "junk-pattern" in not_found[0]["reason"]
    search.assert_not_called()  # quick reject must NOT issue any search


def test_analyze_progress_callback_called_for_every_track(mocker):
    yt_tracks = [
        {"videoId": f"v{i}", "title": f"T{i}",
         "artists": [{"name": "A"}], "duration_seconds": 180}
        for i in range(5)
    ]
    yt = _fake_yt_session(yt_tracks)
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[],
    )

    calls = []

    def cb(done, total, last):
        calls.append((done, total))

    analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir="", progress_callback=cb
    )
    assert len(calls) == 5
    # The "done" counter must monotonically reach the total
    assert max(d for d, _ in calls) == 5
    assert all(t == 5 for _, t in calls)


def test_analyze_shares_one_request_governor_across_every_track(mocker):
    yt_tracks = [
        {"videoId": f"v{i}", "title": f"T{i}",
         "artists": [{"name": "A"}], "duration_seconds": 180}
        for i in range(5)
    ]
    yt = _fake_yt_session(yt_tracks)
    governor = mock.Mock()
    governor.snapshot.return_value = {
        "requests": 12,
        "rate_limited": 1,
        "current_rate": 2.0,
    }
    track_cache = mock.Mock()
    track_cache.get.return_value = None
    failure_cache = mock.Mock()
    failure_cache.has_match_failure.return_value = False
    seen = []

    def fake_search(_session, _track, **kwargs):
        seen.append(kwargs["request_governor"])
        return []

    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        side_effect=fake_search,
    )

    _, _, stats = analyze_ytmusic_against_tidal(
        yt,
        mock.Mock(),
        "any_id",
        output_dir="",
        request_governor=governor,
        track_cache=track_cache,
        failure_cache=failure_cache,
    )

    assert seen == [governor] * 5
    assert stats["tidal_governor"] == governor.snapshot.return_value


def test_analyze_counts_tidal_unavailable_separately(mocker):
    yt = _fake_yt_session([
        {"videoId": "v1", "title": "T1", "artists": [{"name": "A"}]},
        {"videoId": "v2", "title": "T2", "artists": [{"name": "A"}]},
    ])
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service._process_one_track",
        side_effect=[
            ({"yt_id": "v1", "reason": "tidal-unavailable"}, False),
            ({"yt_id": "v2", "reason": "no-candidates"}, False),
        ],
    )

    _, _, stats = analyze_ytmusic_against_tidal(
        yt,
        mocker.Mock(),
        "any_id",
        output_dir="",
        track_cache=mocker.Mock(),
        failure_cache=mocker.Mock(),
    )

    assert stats["tidal_unavailable"] == 1


def test_analyze_empty_playlist_short_circuits(mocker):
    yt = _fake_yt_session([])
    search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates"
    )
    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir=""
    )
    assert (matched, not_found, stats["total"]) == ([], [], 0)
    search.assert_not_called()


# --------------------------------------------------- cache integration
def test_analyze_uses_track_cache_for_known_matches(mocker):
    """If ``track_cache`` has a (yt_id, tidal_id) entry, the analyzer
    must skip the Tidal search for THAT track and return it as a
    direct match. Other (uncached) tracks still get searched."""
    from spotify_to_tidal.infrastructure.cache import TrackMatchCache

    yt_tracks = [
        {"videoId": f"vid{i}", "title": f"Track {i}",
         "artists": [{"name": "Artist"}], "duration_seconds": 180}
        for i in range(4)
    ]
    yt = _fake_yt_session(yt_tracks)
    track_cache = TrackMatchCache()
    track_cache.insert(("vid0", 1000))  # pre-seeded match for vid0

    search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[],
    )
    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id",
        output_dir="", max_workers=2,
        track_cache=track_cache, failure_cache=None,
    )
    assert stats["matched"] == 1
    assert matched[0]["yt_id"] == "vid0"
    assert matched[0]["tidal_id"] == 1000
    assert stats["not_found"] == 3
    # vid0 was served from cache → no search call for it.
    # vid1, vid2, vid3 (not cached) → 3 search calls.
    assert search.call_count == 3
    called_vids = [c.args[1]["videoId"] for c in search.call_args_list]
    assert "vid0" not in called_vids
    assert set(called_vids) == {"vid1", "vid2", "vid3"}


def test_analyze_uses_failure_cache_for_known_failures(mocker):
    """Tracks in the failure cache must be skipped with reason
    'cached-failure' and no Tidal search issued."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    yt_tracks = [
        {"videoId": "vid0", "title": "T0", "artists": [{"name": "A"}],
         "duration_seconds": 180},
        {"videoId": "vid1", "title": "T1", "artists": [{"name": "A"}],
         "duration_seconds": 180},
    ]
    yt = _fake_yt_session(yt_tracks)

    # Shared in-memory DB (StaticPool) so worker threads see the same
    # tables the main thread created. Production uses a file-based
    # SQLite which has the same property by default.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    mocker.patch(
        "spotify_to_tidal.infrastructure.cache.sqlalchemy.create_engine",
        return_value=engine,
    )
    failure_cache = MatchFailureDatabase()
    failure_cache.cache_match_failure("vid0")

    search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[],
    )
    matched, not_found, stats = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir="", max_workers=2,
        track_cache=None, failure_cache=failure_cache,
    )
    assert stats["matched"] == 0
    assert stats["not_found"] == 2
    skipped = next(n for n in not_found if n["yt_id"] == "vid0")
    assert skipped["reason"] == "cached-failure"
    # Only vid1 (not in failure cache) should trigger a search
    assert search.call_count == 1


def test_analyze_writes_successful_match_to_caches(mocker):
    """A successful Tidal match must be cached for next time."""
    from spotify_to_tidal.infrastructure.cache import TrackMatchCache

    yt_tracks = [
        {"videoId": "vid0", "title": "Hit", "artists": [{"name": "Artist"}],
         "duration_seconds": 180},
    ]
    yt = _fake_yt_session(yt_tracks)
    track_cache = TrackMatchCache()

    real = SimpleNamespace(
        id=42, name="Hit", duration=180, version="",
        artists=[SimpleNamespace(name="Artist")],
        artist=SimpleNamespace(name="Artist"),
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[(20.0, real)],
    )
    matched, _, _ = analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir="",
        track_cache=track_cache, failure_cache=None,
    )
    assert matched[0]["tidal_id"] == 42
    # The cache now knows about this mapping
    assert track_cache.get("vid0") == 42


def test_analyze_writes_low_score_to_failure_cache(mocker):
    """A track that searches but scores below threshold must be recorded
    as a future-skip in the failure cache."""
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    yt_tracks = [
        {"videoId": "vid0", "title": "Whatever", "artists": [{"name": "X"}],
         "duration_seconds": 180},
    ]
    yt = _fake_yt_session(yt_tracks)
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    mocker.patch(
        "spotify_to_tidal.infrastructure.cache.sqlalchemy.create_engine",
        return_value=engine,
    )
    failure_cache = MatchFailureDatabase()

    decoy = SimpleNamespace(
        id=99, name="Other", duration=300, version="",
        artists=[SimpleNamespace(name="Different")],
        artist=SimpleNamespace(name="Different"),
    )
    mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[(1.0, decoy)],  # way below threshold
    )
    analyze_ytmusic_against_tidal(
        yt, mock.Mock(), "any_id", output_dir="",
        track_cache=None, failure_cache=failure_cache,
    )
    # Future run with the same cache will skip this track
    assert failure_cache.has_match_failure("vid0") is True
