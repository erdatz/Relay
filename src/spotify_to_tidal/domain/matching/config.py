"""Central, tunable thresholds for the matching modules.

Every matching decision threshold lives here with the long-standing
values as defaults, so precision/recall can be tuned (per source, per
run) by passing a custom :class:`MatchingConfig` — without editing the
scorers. :data:`DEFAULT_MATCHING_CONFIG` is what the modules use when no
config is passed, so behaviour is unchanged by default.

This module is pure: only the standard library.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = ["MatchingConfig", "DEFAULT_MATCHING_CONFIG"]


@dataclass(frozen=True, slots=True)
class MatchingConfig:
    """Tunable matching thresholds. All defaults are the current behaviour.

    Spotify → Tidal (:mod:`spotify_to_tidal.domain.matching.spotify_tidal`):

    * ``name_fuzzy_threshold`` — fuzzy ratio floor in ``name_match``.
    * ``artist_fuzzy_threshold`` — fuzzy ratio floor in ``artist_match``.
    * ``strict_duration_tolerance_seconds`` — tolerance used by the
      strict-duration signal inside ``match_confidence``.
    * ``score_name_weight`` / ``score_artist_weight`` /
      ``score_duration_weight`` — weighted sum in ``match_confidence``.
    * ``strict_*_bonus`` — additive bonuses for each strict signal.
    * ``unrelated_name_cap`` — ceiling applied to ``name_score`` when the
      strict name check fails (keeps unrelated names from floating on the
      fuzzy branch).
    * ``high_confidence_*`` — gates of the score branch in
      ``is_high_confidence_match``.
    * ``similar_album_ratio`` — ``SequenceMatcher`` floor in
      ``is_similar_album``.

    YT Music → Tidal (:mod:`spotify_to_tidal.domain.matching.ytmusic_tidal`):

    * ``yt_score_threshold`` — minimum candidate score to be considered a
      match (the former ``SCORE_THRESHOLD`` module constant).
    """

    name_fuzzy_threshold: float = 0.72
    artist_fuzzy_threshold: float = 0.82
    strict_duration_tolerance_seconds: float = 4.0
    score_name_weight: float = 0.45
    score_artist_weight: float = 0.30
    score_duration_weight: float = 0.25
    strict_name_bonus: float = 0.10
    strict_artist_bonus: float = 0.10
    strict_duration_bonus: float = 0.05
    unrelated_name_cap: float = 0.69
    high_confidence_score: float = 0.88
    high_confidence_artist_score: float = 0.84
    high_confidence_duration_score: float = 0.80
    high_confidence_name_score: float = 0.70
    similar_album_ratio: float = 0.6
    yt_score_threshold: float = 6.0


DEFAULT_MATCHING_CONFIG = MatchingConfig()
