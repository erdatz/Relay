"""Tests for the provider-agnostic matcher (domain/matching/generic.py).

The generic scorer compares two :class:`TrackTokens` fichas:
* an ISRC fast path returns an unambiguous match (score = +inf);
* otherwise the token scoring reused from the YT Music → Tidal matcher
  (title/artist/duration + version/junk penalties) is applied against a
  duck-typed candidate.

Threshold: :data:`SCORE_THRESHOLD` (6.0), tuned for precision over recall.
"""

import pytest

from spotify_to_tidal.domain.matching.generic import (
    SCORE_THRESHOLD,
    is_confident_match,
    pick_best_candidate,
    score_tokens,
)
from spotify_to_tidal.domain.matching.track_tokens import TrackTokens


def tokens(title, artists=("Artist",), duration_ms=200000, isrc=None, source_id=None):
    return TrackTokens(
        title=title,
        artists=tuple(artists),
        duration_ms=duration_ms,
        isrc=isrc,
        source_id=source_id,
    )


class TestIsrcFastPath:
    def test_matching_isrc_wins_even_with_different_titles(self):
        source = tokens("Song One", isrc="USABC1234567")
        candidate = tokens("Completely Different Title", isrc="USABC1234567")
        assert score_tokens(source, candidate) == float("inf")
        assert is_confident_match(source, candidate)

    def test_isrc_is_case_insensitive(self):
        source = tokens("Song One", isrc="USABC1234567")
        candidate = tokens("Song One", isrc="usabc1234567")
        assert score_tokens(source, candidate) == float("inf")

    def test_isrc_on_one_side_only_falls_back_to_fuzzy(self):
        source = tokens("Song One", isrc="USABC1234567")
        candidate = tokens("Song One", isrc=None)
        score = score_tokens(source, candidate)
        assert score != float("inf")
        assert is_confident_match(source, candidate)

    def test_isrc_mismatch_falls_back_to_fuzzy(self):
        source = tokens("Song One", isrc="USABC1234567")
        candidate = tokens("Song One", isrc="GBAAA9876543")
        assert is_confident_match(source, candidate)


class TestTokenScoring:
    def test_exact_title_artists_duration_is_confident(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        candidate = tokens("Song One", artists=("Artist A",), duration_ms=201000)
        assert is_confident_match(source, candidate)

    def test_clearly_unrelated_track_is_rejected(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        candidate = tokens("Totally Different Thing", artists=("Other Artist",), duration_ms=150000)
        assert not is_confident_match(source, candidate)

    def test_missing_artist_overlap_penalises_hard(self):
        # Same title but no shared artist token: the overlap gate subtracts 15.
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        candidate = tokens("Song One", artists=("Nobody Else",), duration_ms=201000)
        assert not is_confident_match(source, candidate)

    def test_close_duration_scores_higher_than_far_duration(self):
        base_source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        close = tokens("Song One", artists=("Artist A",), duration_ms=201000)
        far = tokens("Song One", artists=("Artist A",), duration_ms=800000)
        assert score_tokens(base_source, close) > score_tokens(base_source, far)

    def test_junk_suffixed_candidate_scores_lower(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        clean = tokens("Song One", artists=("Artist A",), duration_ms=201000)
        live = tokens("Song One (Live)", artists=("Artist A",), duration_ms=240000)
        assert score_tokens(source, clean) > score_tokens(source, live)

    def test_same_artist_and_duration_but_no_title_overlap_is_rejected(self):
        # Precisión: artista + duración coincidentes no bastan si el título
        # del candidato no comparte ningún token con el del origen.
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        candidate = tokens("Totally Different", artists=("Artist A",), duration_ms=200000)
        assert not is_confident_match(source, candidate)

    def test_matching_isrc_outranks_duration_penalty(self):
        # A true ISRC hit is unambiguous even when the metadata disagrees.
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000, isrc="USABC1")
        wrong_duration = tokens(
            "Song One", artists=("Artist A",), duration_ms=800000, isrc="USABC1"
        )
        assert score_tokens(source, wrong_duration) == float("inf")

    def test_threshold_is_exposed(self):
        assert SCORE_THRESHOLD > 0


class TestPickBestCandidate:
    def test_returns_highest_scoring_candidate(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        weak = tokens("Something Else", artists=("Artist A",), duration_ms=200000)
        best = tokens("Song One", artists=("Artist A",), duration_ms=199000)
        score, picked = pick_best_candidate(source, [weak, best])
        assert picked is best
        assert score == score_tokens(source, best)

    def test_returns_none_when_all_below_threshold(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        candidates = [
            tokens("Unrelated One", artists=("Other",), duration_ms=120000),
            tokens("Unrelated Two", artists=("Other",), duration_ms=90000),
        ]
        assert pick_best_candidate(source, candidates) == (None, None)

    def test_empty_candidates(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        assert pick_best_candidate(source, []) == (None, None)

    def test_isrc_candidate_wins_over_fuzzy(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000, isrc="USABC1")
        fuzzy = tokens("Song One", artists=("Artist A",), duration_ms=199000)
        isrc = tokens("Song One", artists=("Artist A",), duration_ms=199000, isrc="USABC1")
        _, picked = pick_best_candidate(source, [fuzzy, isrc])
        assert picked is isrc

    def test_ties_keep_first_best(self):
        source = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        first = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        second = tokens("Song One", artists=("Artist A",), duration_ms=200000)
        _, picked = pick_best_candidate(source, [first, second])
        assert picked is first
