"""Tests for :mod:`spotify_to_tidal.domain.matching.config`.

``MatchingConfig`` centralises every tunable matching threshold with the
long-standing values as defaults, so precision/recall can be adjusted
without touching the scorers. These tests pin the defaults and prove the
config is actually read (injection changes behaviour).
"""

from types import SimpleNamespace

import pytest

from spotify_to_tidal.domain.matching.config import (
    DEFAULT_MATCHING_CONFIG,
    MatchingConfig,
)
from spotify_to_tidal.domain.matching.spotify_tidal import (
    artist_match,
    is_high_confidence_match,
    match_confidence,
    name_match,
)
from spotify_to_tidal.domain.matching.ytmusic_tidal import SCORE_THRESHOLD


def _tidal_track(name="Song", artists=("Artist",), duration=180, isrc=None, version=""):
    return SimpleNamespace(
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        duration=duration,
        isrc=isrc,
        version=version,
    )


def _spotify_track(
    name="Song", artists=("Artist",), duration_ms=180_000, isrc=None, track_id="sp123"
):
    return {
        "id": track_id,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc} if isrc else {},
        "duration_ms": duration_ms,
    }


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
def test_defaults_pin_current_thresholds() -> None:
    cfg = MatchingConfig()
    assert cfg.name_fuzzy_threshold == 0.72
    assert cfg.artist_fuzzy_threshold == 0.82
    assert cfg.strict_duration_tolerance_seconds == 4.0
    assert cfg.score_name_weight == 0.45
    assert cfg.score_artist_weight == 0.30
    assert cfg.score_duration_weight == 0.25
    assert cfg.strict_name_bonus == 0.10
    assert cfg.strict_artist_bonus == 0.10
    assert cfg.strict_duration_bonus == 0.05
    assert cfg.unrelated_name_cap == 0.69
    assert cfg.high_confidence_score == 0.88
    assert cfg.high_confidence_artist_score == 0.84
    assert cfg.high_confidence_duration_score == 0.80
    assert cfg.high_confidence_name_score == 0.70
    assert cfg.similar_album_ratio == 0.6
    assert cfg.yt_score_threshold == 6.0


def test_score_threshold_constant_matches_config_default() -> None:
    assert SCORE_THRESHOLD == DEFAULT_MATCHING_CONFIG.yt_score_threshold


def test_config_is_frozen() -> None:
    with pytest.raises(Exception):
        DEFAULT_MATCHING_CONFIG.name_fuzzy_threshold = 0.5  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Injection actually changes behaviour
# ---------------------------------------------------------------------------
def test_name_match_fuzzy_threshold_is_configurable() -> None:
    # "Thriller" vs "Thriler": no substring/compact overlap, fuzzy ratio
    # ~0.93 — above the default 0.72 but below a strict 1.0.
    tidal = _tidal_track(name="Thriler")
    spotify = _spotify_track(name="Thriller")
    assert name_match(tidal, spotify) is True
    strict = MatchingConfig(name_fuzzy_threshold=1.0)
    assert name_match(tidal, spotify, config=strict) is False


def test_artist_match_fuzzy_threshold_is_configurable() -> None:
    # Disjoint tokens ("artist" vs "banana"): only the fuzzy fallback can
    # match, and its ratio (~0.17) clears a 0.0 threshold but not 0.82.
    tidal = _tidal_track(artists=("Artist",))
    spotify = _spotify_track(artists=("Banana",))
    assert artist_match(tidal, spotify) is False
    lax = MatchingConfig(artist_fuzzy_threshold=0.0)
    assert artist_match(tidal, spotify, config=lax) is True


def test_match_confidence_weights_are_configurable() -> None:
    # Weights name=1.0 / artist=0 / duration=0 with no bonuses make the
    # score equal the raw name signal, proving the weights are read.
    tidal = _tidal_track(name="Song (Remix)")
    spotify = _spotify_track(name="Song")
    cfg = MatchingConfig(
        score_name_weight=1.0,
        score_artist_weight=0.0,
        score_duration_weight=0.0,
        strict_name_bonus=0.0,
        strict_artist_bonus=0.0,
        strict_duration_bonus=0.0,
    )
    score, details = match_confidence(tidal, spotify, config=cfg)
    assert score == pytest.approx(details["name_score"])


def test_high_confidence_thresholds_are_configurable() -> None:
    # Borderline case: XOR name exclusion ("Song (Remix)" vs "Song")
    # caps name_score at 0.69, under the default 0.70 gate — but a relaxed
    # config accepts it.
    tidal = _tidal_track(name="Song (Remix)", isrc=None)
    spotify = _spotify_track(name="Song", isrc=None)
    assert is_high_confidence_match(tidal, spotify) is False
    relaxed = MatchingConfig(high_confidence_name_score=0.5)
    assert is_high_confidence_match(tidal, spotify, config=relaxed) is True


def test_process_one_track_uses_configured_score_threshold(mocker) -> None:
    """The YT pipeline consults ``yt_score_threshold`` end-to-end."""
    from spotify_to_tidal.services.ytmusic_sync_service import _process_one_track

    tidal_track = SimpleNamespace(
        id=42,
        name="Song",
        artist=SimpleNamespace(name="Artist"),
        share_url="http://x",
    )
    search = mocker.patch(
        "spotify_to_tidal.services.ytmusic_sync_service.search_tidal_candidates",
        return_value=[(5.5, tidal_track)],
    )
    yt_track = {
        "videoId": "vid1",
        "title": "Song",
        "artists": [{"name": "Artist"}],
        "duration_seconds": 240,
    }

    record, is_matched = _process_one_track(yt_track, mocker.Mock(), skip_junk=False)
    assert is_matched is False
    assert record["reason"].startswith("low-score")
    assert (
        search.call_args.kwargs["score_threshold"]
        == DEFAULT_MATCHING_CONFIG.yt_score_threshold
    )

    record, is_matched = _process_one_track(
        yt_track,
        mocker.Mock(),
        skip_junk=False,
        matching_config=MatchingConfig(yt_score_threshold=5.0),
    )
    assert is_matched is True
    assert record["tidal_id"] == 42
    assert search.call_args.kwargs["score_threshold"] == 5.0
