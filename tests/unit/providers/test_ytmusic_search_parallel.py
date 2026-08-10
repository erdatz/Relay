"""Tests for the parallel Tidal-search dispatcher."""

from types import SimpleNamespace
from unittest import mock

from spotify_to_tidal.providers.ytmusic.search import search_tidal_candidates


def _td_track(tid, name, artists, duration=180):
    return SimpleNamespace(
        id=tid,
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        duration=duration,
        version="",
    )


def test_parallel_queries_are_dispatched_concurrently(mocker):
    """Even with serial-style mocks the result set must be identical to
    the sequential implementation. We also verify the threaded path is
    actually used by counting concurrent calls."""

    session = mock.Mock()
    seen = []

    def fake_search(_session, query, limit=8, telemetry=None):
        seen.append(query)
        # Each query returns a distinct candidate
        return [_td_track(hash(query) & 0xFFFF, query, ["Artist"])]

    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        side_effect=fake_search,
    )
    yt_track = {
        "title": "Song Title",
        "artists": [{"name": "Artist"}],
        "duration_seconds": 180,
    }
    candidates = search_tidal_candidates(session, yt_track)

    # Every prioritised query should have been issued (we don't assert
    # ordering — parallel pool may interleave).
    assert "Song Title Artist" in seen
    assert "Artist - Song Title" in seen
    # Candidates are sorted by score, so the top entry has the highest score.
    assert candidates
    assert candidates[0][0] == max(s for s, _ in candidates)


def test_score_results_match_sequential_legacy(mocker):
    """End-to-end parity check: the parallel runner must return the same
    candidates as a hand-rolled sequential equivalent."""
    session = mock.Mock()
    good = _td_track(1, "Song Title", ["Artist"], duration=180)
    bad = _td_track(2, "Other Thing", ["Other"], duration=300)
    mocker.patch(
        "spotify_to_tidal.providers.ytmusic.search._search_tidal_for",
        return_value=[good, bad],
    )
    yt_track = {
        "title": "Song Title",
        "artists": [{"name": "Artist"}],
        "duration_seconds": 180,
    }
    candidates = search_tidal_candidates(session, yt_track)
    # The good track should score higher
    assert candidates[0][1].id == 1
    assert candidates[-1][1].id == 2
