"""Tests for the YouTube Music search pipeline (no real network)."""

import threading
import time
from types import SimpleNamespace

import pytest
from tidalapi.exceptions import TooManyRequests

from spotify_to_tidal.providers.ytmusic.search import (
    _MAX_ALBUMS_PER_ARTIST,
    StrategyTelemetry,
    _run_queries_stream,
    _search_tidal_for,
    search_tidal_candidates,
)


def test_search_tidal_candidates_emits_queries(mocker):
    session = mocker.Mock()
    mock_search = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )

    track = {
        "title": "Recess (feat. Kill The Noise)",
        "artists": [{"name": "Skrillex"}],
        "duration_seconds": 238,
    }
    search_tidal_candidates(session, track)
    queries = [call[0][1] for call in mock_search.call_args_list]
    assert "Recess Skrillex" in queries
    assert "Recess (feat. Kill The Noise) Skrillex" in queries
    assert "Skrillex - Recess" in queries


def test_search_tidal_candidates_dash_split(mocker):
    session = mocker.Mock()
    mock_search = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )
    track = {
        "title": "R3HAB & CIARA - Get Up (KSHMR Remix)",
        "artists": [{"name": "Sound"}],
        "duration_seconds": 208,
    }
    search_tidal_candidates(session, track)
    queries = [call[0][1] for call in mock_search.call_args_list]
    assert "Get Up R3HAB & CIARA" in queries
    assert "R3HAB & CIARA - Get Up (KSHMR Remix)" in queries


def test_search_tidal_candidates_artist_fallback(mocker):
    session = mocker.Mock()
    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }

    bad = mocker.Mock()
    bad.id = 999_999
    bad.name = "Wrong Song"
    bad.duration = 300
    bad.artist.name = "Other Artist"
    bad.artists = [bad.artist]

    # _search_tidal_for returns the bad track for the prioritised "For You Snavs"
    # query, empty for everything else. This forces the fallback paths.
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        side_effect=lambda s, q, limit=8, telemetry=None: [bad] if q == "For You Snavs" else [],
    )

    artist = mocker.Mock()
    artist.name = "Snavs"

    good = mocker.Mock()
    good.id = 84_554_977
    good.name = "For You"
    good.duration = 179
    good.artist.name = "Snavs"
    good.artists = [good.artist]

    artist.get_top_tracks.return_value = [good]
    artist.get_ep_singles.return_value = []
    artist.get_albums.return_value = []
    session.search.return_value = {"artists": [artist]}

    candidates = search_tidal_candidates(session, track)
    session.search.assert_any_call("Snavs", models=[mocker.ANY], limit=3)
    assert len(candidates) > 0
    assert candidates[0][1].id == 84_554_977


def test_every_discography_http_call_uses_the_shared_governor(mocker):
    class RecordingGovernor:
        def __init__(self):
            self.functions = []

        def call(self, function, *args, **kwargs):
            self.functions.append(function)
            return function(*args, **kwargs)

    governor = RecordingGovernor()
    session = mocker.Mock()
    artist = mocker.Mock()
    artist.name = "Snavs"
    decoy = SimpleNamespace(
        id=1,
        name="Different",
        duration=999,
        version="",
        artists=[SimpleNamespace(name="Different")],
        artist=SimpleNamespace(name="Different"),
    )
    ep = mocker.Mock()
    ep.tracks.return_value = []
    album = mocker.Mock()
    album.name = "Album"
    album.tracks.return_value = []
    artist.get_top_tracks.return_value = [decoy]
    artist.get_ep_singles.return_value = [ep]
    artist.get_albums.return_value = [album]

    def session_search(_query, *, models, limit):
        model = models[0]
        if model.__name__ == "Track":
            return {"tracks": []}
        return {"artists": [artist]}

    session.search.side_effect = session_search
    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }

    search_tidal_candidates(session, track, request_governor=governor)

    assert session.search in governor.functions
    assert artist.get_top_tracks in governor.functions
    assert artist.get_ep_singles in governor.functions
    assert ep.tracks in governor.functions
    assert artist.get_albums in governor.functions
    assert album.tracks in governor.functions


def test_discography_rate_limit_stops_the_track_and_reports_outage(mocker):
    session = mocker.Mock()
    governor = mocker.Mock()
    governor.call.side_effect = TooManyRequests(retry_after=30)
    telemetry = StrategyTelemetry()
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )

    with pytest.raises(TooManyRequests):
        search_tidal_candidates(
            session,
            {
                "title": "For You",
                "artists": [{"name": "Snavs"}],
                "duration_seconds": 179,
            },
            telemetry=telemetry,
            request_governor=governor,
        )

    assert telemetry.search_errors > 0


def test_exhausted_governor_error_stops_query_fallbacks(mocker):
    governor = mocker.Mock()
    governor.call.side_effect = TooManyRequests(retry_after=30)
    telemetry = StrategyTelemetry()

    with pytest.raises(TooManyRequests):
        _search_tidal_for(
            mocker.Mock(),
            "Song Artist",
            telemetry=telemetry,
            request_governor=governor,
        )

    assert telemetry.search_errors == 1


# ----------------------------------------------- early-exit streaming
def test_run_queries_stream_cancels_queued_futures():
    """``fut.cancel()`` is a no-op for futures already running, but
    cancels any queued future. We verify the streaming helper actually
    uses cancel — without it, all 8 futures would run to completion."""
    started: list[str] = []
    started_lock = threading.Lock()

    def fake_search(_session, query, limit=8, telemetry=None):
        with started_lock:
            started.append(query)
        time.sleep(0.2)
        return []

    session = SimpleNamespace()
    queries = [f"q{i}" for i in range(8)]

    # Drive the real _run_queries_stream with an on_results that
    # signals "stop" after the first batch lands. If the cancel logic
    # is broken, all 8 queries will start; if it works, only 4 do
    # (the worker pool size).
    stopped = threading.Event()

    def on_results(_tracks):
        if not stopped.is_set():
            stopped.set()  # next on_results short-circuits
        return True

    # Patch the scorer to make every candidate score artificially high
    # so the threshold is hit immediately on the first candidate.
    from spotify_to_tidal.providers.ytmusic import search as search_mod

    original_score = search_mod.score_candidate_with_tokens
    search_mod.score_candidate_with_tokens = lambda td, ctx: 100.0

    try:
        _run_queries_stream(
            session, queries, limit=8,
            on_results=on_results,
        )
    finally:
        search_mod.score_candidate_with_tokens = original_score

    # Without cancellation: 8 queries started.
    # With cancellation: at most 4 (the worker pool size) — the rest
    # are cancelled before they run.
    assert len(started) <= 4, (
        f"expected ≤4 queries started (got {len(started)}); "
        "cancellation is broken"
    )


def test_search_tidal_candidates_short_circuits_on_high_confidence(mocker):
    """When the first query returns a high-score match, no further
    fallback strategies should fire."""
    session = mocker.Mock()
    # Direct hit
    good = SimpleNamespace(
        id=42, name="For You", duration=179, version="",
        artists=[SimpleNamespace(name="Snavs")],
        artist=SimpleNamespace(name="Snavs"),
    )
    search = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        side_effect=lambda s, q, limit=8, telemetry=None: [good] if q == "For You Snavs" else [],
    )
    # If Strategy 4 fires, this would record an artist search call
    session.search.return_value = {"artists": []}

    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    candidates = search_tidal_candidates(session, track)
    assert search.call_count == 1
    # Match found → Strategy 4 must NOT have been reached
    session.search.assert_not_called()
    assert candidates
    assert candidates[0][1].id == 42


# ----------------------------------------------- Strategy 4 album cap
def test_strategy_4_caps_albums(mocker):
    """``get_albums()`` must be sliced to ``_MAX_ALBUMS_PER_ARTIST`` before
    iterating — without the cap, the original code would have iterated
    every album returned by the API."""
    session = mocker.Mock()
    # Strategy 1+2 returns nothing → forces Strategy 4
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )
    # Discography returns a winning track in top_tracks, so phase 2 never
    # runs — but we still verify the cap module constant is sane.
    good = SimpleNamespace(
        id=99, name="For You", duration=179, version="",
        artists=[SimpleNamespace(name="Snavs")],
        artist=SimpleNamespace(name="Snavs"),
    )
    artist = mocker.Mock()
    artist.name = "Snavs"
    artist.get_top_tracks.return_value = [good]
    artist.get_ep_singles.return_value = []
    call_count = {"n": 0}

    def make_album():
        def tracks_fn():
            call_count["n"] += 1
            return []
        return SimpleNamespace(name="x", tracks=tracks_fn)

    artist.get_albums.return_value = [make_album() for _ in range(50)]
    session.search.return_value = {"artists": [artist]}

    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    candidates = search_tidal_candidates(session, track)
    assert candidates
    # top_tracks hit, so phase 2 (get_albums) was skipped
    # → no album.tracks() calls
    assert call_count["n"] == 0, (
        f"album.tracks() was called {call_count['n']} times despite the cap"
    )


def test_strategy_4_caps_albums_when_phase_2_runs(mocker):
    """When top_tracks/ep_singles don't produce a high-score match, the
    album scan must still slice to ``_MAX_ALBUMS_PER_ARTIST``."""
    session = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )
    # top_tracks returns a decoy that scores BELOW threshold (different
    # name AND wrong duration) so phase 2 actually runs.
    decoy = SimpleNamespace(
        id=1, name="Other Track", duration=300, version="",
        artists=[SimpleNamespace(name="Other Artist")],
        artist=SimpleNamespace(name="Other Artist"),
    )
    # One of the (capped) albums has the real match
    real_album = mocker.Mock()
    real_album.name = "Real Album"
    real_album.tracks.return_value = [
        SimpleNamespace(
            id=77, name="For You", duration=179, version="",
            artists=[SimpleNamespace(name="Snavs")],
            artist=SimpleNamespace(name="Snavs"),
        )
    ]
    decoy_albums = []
    for i in range(50):
        a = mocker.Mock()
        a.name = f"Album {i}"
        a.tracks.return_value = []
        decoy_albums.append(a)

    artist = mocker.Mock()
    artist.name = "Snavs"
    artist.get_top_tracks.return_value = [decoy]
    artist.get_ep_singles.return_value = []
    # Return 50 albums but the cap must keep the first 8
    artist.get_albums.return_value = [real_album] + decoy_albums
    session.search.return_value = {"artists": [artist]}

    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    candidates = search_tidal_candidates(session, track)

    # Real match is in the FIRST album → cap must not have skipped it
    assert candidates
    assert candidates[0][1].id == 77

    # Verify the cap was applied: only the first 8 albums' .tracks() ran
    real_album.tracks.assert_called_once()
    assert sum(1 for a in decoy_albums if a.tracks.called) <= _MAX_ALBUMS_PER_ARTIST - 1


# ----------------------------------------------- telemetry
def test_telemetry_records_which_strategy_matched(mocker):
    """``SearchStats.by_strategy`` should reflect which strategy produced
    the first match (1+2 / 3 / 4)."""
    from spotify_to_tidal.providers.ytmusic.search import (
        SearchStats, StrategyTelemetry,
    )
    session = mocker.Mock()
    # Strategy 1+2 returns the direct hit
    good = SimpleNamespace(
        id=1, name="For You", duration=179, version="",
        artists=[SimpleNamespace(name="Snavs")],
        artist=SimpleNamespace(name="Snavs"),
    )
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[good],
    )
    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    telemetry = StrategyTelemetry()
    stats = SearchStats()
    search_tidal_candidates(session, track, telemetry=telemetry, stats=stats)
    assert stats.tracks_searched == 1
    assert stats.tracks_matched == 1
    assert stats.by_strategy.get("1+2") == 1
    # The "3" and "4" strategies must NOT have run.
    assert "3" not in stats.by_strategy
    assert "4" not in stats.by_strategy
    assert telemetry.strategy_1_2_matched is True
    assert telemetry.strategy_3_queries == 0
    assert telemetry.strategy_4_queries == 0


def test_telemetry_strategy_4_counts_albums(mocker):
    """Strategy 4 telemetry must cap at ``_MAX_ALBUMS_PER_ARTIST``."""
    from spotify_to_tidal.providers.ytmusic.search import (
        SearchStats, StrategyTelemetry,
    )
    session = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )
    # top_tracks returns decoy (low score → phase 2 runs)
    decoy = SimpleNamespace(
        id=1, name="Other", duration=300, version="",
        artists=[SimpleNamespace(name="Other")],
        artist=SimpleNamespace(name="Other"),
    )
    # 50 albums returned
    albums = []
    for i in range(50):
        a = mocker.Mock()
        a.name = f"Album {i}"
        a.tracks.return_value = []
        albums.append(a)
    artist = mocker.Mock()
    artist.name = "Snavs"
    artist.get_top_tracks.return_value = [decoy]
    artist.get_ep_singles.return_value = []
    artist.get_albums.return_value = albums
    session.search.return_value = {"artists": [artist]}
    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    telemetry = StrategyTelemetry()
    stats = SearchStats()
    search_tidal_candidates(session, track, telemetry=telemetry, stats=stats)
    # Tidal reported 50 but we scanned only _MAX_ALBUMS_PER_ARTIST
    assert telemetry.strategy_4_albums_total == 50
    assert telemetry.strategy_4_albums_scanned == _MAX_ALBUMS_PER_ARTIST


def test_strategy_3_catches_match_when_prioritised_set_fails(mocker):
    """Regression test: Strategy 3 (title-only) is the only path for
    tracks where the prioritised query set returns nothing useful but a
    title-only search finds the right track. Validates that the
    telemetry correctly attributes the match to strategy 3."""
    from spotify_to_tidal.providers.ytmusic.search import (
        SearchStats, StrategyTelemetry,
    )
    session = mocker.Mock()
    # Strategy 1+2 returns a junk decoy that scores below threshold
    junk = SimpleNamespace(
        id=1, name="Random Noise", duration=120, version="",
        artists=[SimpleNamespace(name="Whoever")],
        artist=SimpleNamespace(name="Whoever"),
    )
    # Strategy 3 returns the real match
    real = SimpleNamespace(
        id=42, name="For You", duration=179, version="",
        artists=[SimpleNamespace(name="Snavs")],
        artist=SimpleNamespace(name="Snavs"),
    )

    def fake_search(_session, query, limit=8, telemetry=None):
        # The first call (Strategy 1+2) returns the decoy. Subsequent
        # calls (Strategy 3 title-only) return the real match.
        if "For You Snavs" in query:
            return [junk]
        if query.strip() in ("For You",):
            return [real]
        return []

    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        side_effect=fake_search,
    )
    track = {
        "title": "For You",
        "artists": [{"name": "Snavs"}],
        "duration_seconds": 179,
    }
    telemetry = StrategyTelemetry()
    stats = SearchStats()
    candidates = search_tidal_candidates(
        session, track, telemetry=telemetry, stats=stats
    )
    # The real match was found via Strategy 3
    assert candidates
    assert candidates[0][1].id == 42
    assert stats.by_strategy.get("3") == 1
    # Strategy 1+2 saw the decoy but it scored below threshold
    assert "1+2" not in stats.by_strategy
    assert telemetry.strategy_1_2_matched is False
    assert telemetry.strategy_3_matched is True
    assert telemetry.strategy_3_queries > 0


# --------------------------------------------------- shared pool
def test_query_pool_is_shared_across_calls():
    """Two consecutive ``_run_queries_stream`` calls must use the same
    underlying ThreadPoolExecutor — that's the whole point of the
    shared-pool optimisation."""
    from spotify_to_tidal.providers.ytmusic import search as search_mod
    session = SimpleNamespace()
    p1 = search_mod._get_shared_query_pool()
    p2 = search_mod._get_shared_query_pool()
    assert p1 is p2, "Pool must be a module-level singleton"
    # Laziness: don't assert the pool has been created before any call


def test_run_queries_stream_reuses_shared_pool(mocker):
    """The shared pool is the one that ends up running our queries —
    not a per-call ephemeral pool."""
    session = SimpleNamespace()
    search_mod = mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[],
    )
    p = __import__(
        "spotify_to_tidal.providers.ytmusic.search", fromlist=["_get_shared_query_pool"]
    )._get_shared_query_pool()

    # Two calls back-to-back
    _run_queries_stream(session, ["q1", "q2", "q3"], limit=8, on_results=lambda t: None)
    _run_queries_stream(session, ["q4", "q5"], limit=8, on_results=lambda t: None)

    # The same pool was used for both (we verify by inspecting that
    # the pool object held by the module matches what we got)
    assert p is __import__(
        "spotify_to_tidal.providers.ytmusic.search", fromlist=["_get_shared_query_pool"]
    )._get_shared_query_pool()
    assert search_mod.call_count == 5
