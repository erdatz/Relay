"""Tests for the YT-context cache + parity with the legacy scorer."""

from types import SimpleNamespace

from spotify_to_tidal.domain.matching.ytmusic_tidal import (
    build_yt_context,
    score_candidate,
    score_candidate_with_context,
)


def _td_track(name, artists, duration=180, version=""):
    return SimpleNamespace(
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        duration=duration,
        version=version,
    )


def test_build_yt_context_pre_tokenises():
    ctx = build_yt_context(
        "Boom (feat. MOTi)", ["Major Lazer", "MOTi"], yt_duration_ms=187_000
    )
    assert ctx.title == "Boom (feat. MOTi)"
    assert ctx.duration_ms == 187_000
    assert ctx.artists_clean == ("major lazer", "moti")
    assert "boom" in ctx.core_title.lower()
    assert ctx.title_has_instrumental is False
    assert "remix" in ctx.version_flags  # all version terms tracked


def test_score_with_context_matches_legacy_scorer_for_perfect_match():
    """If both code paths score the same track they must agree exactly."""
    track = _td_track("Stole the Show", ["Kygo", "Parson James"], duration=223)
    legacy = score_candidate(track, "Stole the Show", ["Kygo", "Parson James"], 223_000)
    ctx = build_yt_context("Stole the Show", ["Kygo", "Parson James"], 223_000)
    fast = score_candidate_with_context(track, ctx)
    assert fast == legacy


def test_score_with_context_matches_legacy_scorer_for_cover():
    cover = _td_track(
        "Stole the Show (Originally Performed by Kygo Feat Parson James)",
        ["Ethan Reid"],
        duration=226,
    )
    yt_title, yt_artists, yt_dur = "Stole the Show", ["Kygo", "Parson James"], 223_000
    legacy = score_candidate(cover, yt_title, yt_artists, yt_dur)
    fast = score_candidate_with_context(
        cover, build_yt_context(yt_title, yt_artists, yt_dur)
    )
    assert fast == legacy


def test_score_with_context_handles_none_track():
    ctx = build_yt_context("x", ["x"], 100)
    assert score_candidate_with_context(None, ctx) == float("-inf")


def test_context_reused_across_candidates_gives_same_results():
    """Build the context once, score N candidates, then check parity."""
    ctx = build_yt_context("Boom", ["Major Lazer"], 187_000)
    cands = [
        _td_track("Boom", ["Major Lazer"], duration=187),
        _td_track("Boom Boom", ["Other Artist"], duration=185),
        _td_track("Boom (Karaoke version)", ["KaraokeTV"], duration=190),
    ]
    fast_scores = [score_candidate_with_context(c, ctx) for c in cands]
    legacy_scores = [
        score_candidate(c, "Boom", ["Major Lazer"], 187_000) for c in cands
    ]
    assert fast_scores == legacy_scores
