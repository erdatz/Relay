"""Provider-agnostic track matching.

Compares two :class:`TrackTokens` fichas — one for the source track, one
for a candidate returned by any destination's search — and decides
whether they are the same song:

* **ISRC fast path** — when both sides carry an ISRC and they agree
  (case-insensitive), the match is unambiguous (score ``+inf``).
* **Token scoring** — otherwise the source ficha is scored against the
  candidate with the token overlap / duration / version / junk logic
  reused from :mod:`.ytmusic_tidal` (duck-typed candidate), which is
  already tuned for precision over recall.

Candidates scoring below :data:`SCORE_THRESHOLD` (6.0,
``MatchingConfig.yt_score_threshold``) are rejected — a playlist with
weird tracks lands in the not-found list instead of being silently
mismatched.

Pure module: only the standard library plus sibling domain modules.
"""

from __future__ import annotations

from typing import Any

from .config import DEFAULT_MATCHING_CONFIG
from .track_tokens import TrackTokens
from .ytmusic_tidal import (
    SCORE_THRESHOLD,
    build_tidal_candidate_tokens,
    build_yt_context,
    score_candidate_with_tokens,
)

__all__ = [
    "SCORE_THRESHOLD",
    "is_confident_match",
    "pick_best_candidate",
    "score_tokens",
]


class _Artist:
    """Duck-typed artist (``.name``) for the shared candidate tokeniser."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name


class _Candidate:
    """Duck-typed track (``.name`` / ``.artists`` / ``.duration`` / ``.version``)
    so :func:`build_tidal_candidate_tokens` can tokenise any ficha."""

    __slots__ = ("name", "artists", "duration", "version")

    def __init__(self, tokens: TrackTokens) -> None:
        self.name = tokens.title
        self.artists = [_Artist(a) for a in tokens.artists]
        self.duration = tokens.duration_ms / 1000.0 if tokens.duration_ms else 0
        self.version = None


def score_tokens(source: TrackTokens, candidate: TrackTokens) -> float:
    """Confidence score of ``candidate`` as a match for ``source``.

    Returns ``float("inf")`` for an unambiguous ISRC match. Values below
    :data:`SCORE_THRESHOLD` are not considered matches.
    """
    if source.isrc and candidate.isrc:
        if source.isrc.upper() == candidate.isrc.upper():
            return float("inf")
    ctx = build_yt_context(source.title, list(source.artists), source.duration_ms)
    candidate_tokens = build_tidal_candidate_tokens(_Candidate(candidate))
    score = score_candidate_with_tokens(candidate_tokens, ctx)
    # Guard de precisión (no presente en el scorer YT→Tidal, cuyo título de
    # origen suele llevar ruido): con un título de origen limpio, un candidato
    # que no comparte NINGÚN token de título no puede ser la misma canción,
    # aunque artista y duración coincidan (evita falsos positivos por
    # "mismo artista + misma duración" contra títulos distintos).
    if ctx.core_title_tokens and not any(
        tok in candidate_tokens.core_title for tok in ctx.core_title_tokens
    ):
        score -= 12.0
    return score


def is_confident_match(source: TrackTokens, candidate: TrackTokens) -> bool:
    """True when ``candidate`` is a high-confidence match for ``source``."""
    return score_tokens(source, candidate) >= SCORE_THRESHOLD


def pick_best_candidate(
    source: TrackTokens, candidates: list[TrackTokens]
) -> tuple[float | None, TrackTokens | None]:
    """Return ``(score, best)`` for the highest-scoring candidate.

    ``(None, None)`` when no candidate reaches :data:`SCORE_THRESHOLD`
    (or the list is empty). Ties keep the first best candidate, matching
    the deterministic-first behaviour of the existing search pipelines.
    """
    best_score: float | None = None
    best: TrackTokens | None = None
    for candidate in candidates:
        score = score_tokens(source, candidate)
        if score >= SCORE_THRESHOLD and (best_score is None or score > best_score):
            best_score = score
            best = candidate
    return best_score, best
