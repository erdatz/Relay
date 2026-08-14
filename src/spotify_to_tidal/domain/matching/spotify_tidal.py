"""Spotify → Tidal matching.

This module is pure: it only depends on :mod:`.text` and the standard
library. Tidal "tracks" are passed in as duck-typed objects (the real
``tidalapi.Track`` is used in production, mock objects in tests) and
Spotify tracks as the :class:`SpotifyTrack` TypedDict shape from
:mod:`spotify_to_tidal.domain.models.spotify_types`.

Public entry points:

* :func:`is_high_confidence_match` — boolean decision used by sync flows.
* :func:`match_confidence` — returns ``(score, details)`` for ranking.
* :func:`match` — convenience boolean wrapper used by the matcher cache.
* :func:`is_similar_album` — used by the album-first search strategy.
"""

from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any, Sequence, Set

from .config import DEFAULT_MATCHING_CONFIG, MatchingConfig
from .text import canonicalize_text, compact_text, fuzzy_ratio, simple

__all__ = [
    "isrc_match",
    "duration_match",
    "name_match",
    "artist_match",
    "match_confidence",
    "is_high_confidence_match",
    "match",
    "is_similar_album",
]


# ---------------------------------------------------------------------------
# Atomic checks
# ---------------------------------------------------------------------------
def isrc_match(tidal_track: Any, spotify_track: dict) -> bool:
    """True if Spotify's ISRC matches Tidal's ISRC.

    ISRC is case-insensitive per spec (Spotify and Tidal casing differs
    in the wild), so both sides are compared uppercased. A missing ISRC
    on either side is a mismatch, never a crash.
    """
    spotify_isrc = spotify_track.get("external_ids", {}).get("isrc")
    if not spotify_isrc:
        return False
    tidal_isrc = getattr(tidal_track, "isrc", None)
    return bool(tidal_isrc) and tidal_isrc.upper() == spotify_isrc.upper()


def duration_match(tidal_track: Any, spotify_track: dict, tolerance: float = 2) -> bool:
    """True if durations differ by less than ``tolerance`` seconds.

    A missing duration on either side is a mismatch, never a crash
    (tidalapi can return ``None`` for some tracks).
    """
    tidal_duration = getattr(tidal_track, "duration", None)
    spotify_duration = spotify_track.get("duration_ms")
    if tidal_duration is None or not spotify_duration:
        return False
    return abs(tidal_duration - spotify_duration / 1000) < tolerance


def name_match(
    tidal_track: Any,
    spotify_track: dict,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> bool:
    """Strict-but-tolerant title comparison.

    * Rejects cross-contamination of ``instrumental``, ``acapella`` and
      ``remix`` (so an instrumental Tidal track never matches a vocal
      Spotify track).
    * Then accepts substring matches or a fuzzy ratio ≥ 0.72.

    Both inputs are canonicalised exactly **once** at the top — the
    legacy implementation re-ran ``canonicalize_text`` four+ times on
    the same string per call. The ``lru_cache`` in
    :func:`canonicalize_text` deduplicates across calls anyway, but
    avoiding the function-call overhead also matters when this is
    invoked tens of thousands of times per sync.
    """
    sp_name_raw = spotify_track["name"]
    sp_canon_full = canonicalize_text(sp_name_raw)
    td_full_raw = tidal_track.name + " " + (tidal_track.version or "")
    td_canon_full = canonicalize_text(td_full_raw)

    # Exclusion rules: forbid the pattern on one side but not the other.
    # ``live``/``acoustic``/``edit``/``version`` matter as much as the
    # original three — without them "Song" would silently match
    # "Song (Live)" or "Song (Radio Edit)" when artist + duration
    # also pass. Matching is per canonical token (word boundary), so
    # "Alive" does not trip the "live" rule and "Deluxe Edition"
    # does not trip the "edit" rule.
    sp_tokens = set(sp_canon_full.split())
    td_tokens = set(td_canon_full.split())
    for pattern in (
        "instrumental",
        "acapella",
        "remix",
        "live",
        "acoustic",
        "edit",
        "version",
    ):
        if (pattern in sp_tokens) != (pattern in td_tokens):
            return False

    spotify_name = simple(sp_name_raw)
    tidal_name = tidal_track.name + " " + (tidal_track.version or "")

    sp_canon = canonicalize_text(spotify_name)
    td_canon = canonicalize_text(tidal_name)
    if not sp_canon or not td_canon:
        return False

    if sp_canon in td_canon:
        return True
    if compact_text(spotify_name) in compact_text(tidal_name):
        return True

    return fuzzy_ratio(spotify_name, tidal_name) >= config.name_fuzzy_threshold


def _split_artist_name(artist: str) -> list[str]:
    """Split a composite artist name on the standard separators.

    Handles ``A and B``, ``A & B``, ``A, B`` and ``A x B`` (all
    case-insensitive). Returns ``[artist]`` if no separator is present.
    """
    normalized = canonicalize_text(artist)
    if " and " in normalized:
        return normalized.split(" and ")
    lowered = artist.lower()
    for sep in (",", "&", " x "):
        if sep in lowered:
            return artist.split(sep)
    return [artist]


def _artist_tokens(names: Sequence[str]) -> Set[str]:
    canon = {
        simple(canonicalize_text(x)) for x in names if canonicalize_text(x)
    }
    compact = {
        simple(compact_text(x)) for x in names if compact_text(x)
    }
    return canon | compact


def artist_match(
    tidal: Any,
    spotify: dict,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> bool:
    """Token-based artist comparison with a fuzzy fallback
    (≥ ``config.artist_fuzzy_threshold``)."""
    tidal_names: list[str] = []
    for artist in tidal.artists:
        tidal_names.extend(_split_artist_name(artist.name))
    tidal_artists = _artist_tokens(tidal_names)

    spotify_names: list[str] = []
    for artist in spotify["artists"]:
        spotify_names.extend(_split_artist_name(artist["name"]))
    spotify_artists = _artist_tokens(spotify_names)

    if tidal_artists & spotify_artists:
        return True

    for ta in tidal_artists:
        for sa in spotify_artists:
            if SequenceMatcher(None, ta, sa).ratio() >= config.artist_fuzzy_threshold:
                return True
    return False


# ---------------------------------------------------------------------------
# Confidence scoring
# ---------------------------------------------------------------------------
def match_confidence(
    tidal_track: Any,
    spotify_track: dict,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> tuple[float, dict]:
    """Return ``(score, details)`` for a Tidal candidate.

    A score of 1.0 means ISRC match. The details dict contains the
    individual signals so callers can apply their own thresholds.
    """
    spotify_name = simple(spotify_track.get("name"))
    spotify_artists = " ".join(
        a.get("name", "") for a in spotify_track.get("artists", [])
    )
    spotify_duration = spotify_track.get("duration_ms", 0) / 1000
    tidal_duration = getattr(tidal_track, "duration", None)

    name_score = fuzzy_ratio(
        tidal_track.name + " " + (tidal_track.version or ""), spotify_name
    )
    artist_score = max(
        [fuzzy_ratio(a.name, spotify_artists) for a in tidal_track.artists] or [0.0]
    )
    duration_score = (
        max(0.0, 1 - min(abs(tidal_duration - spotify_duration), 10) / 10)
        if tidal_duration is not None
        else 0.0
    )
    strict_name = name_match(tidal_track, spotify_track, config)
    strict_artist = artist_match(tidal_track, spotify_track, config)
    strict_duration = duration_match(
        tidal_track, spotify_track, tolerance=config.strict_duration_tolerance_seconds
    )
    isrc_ok = isrc_match(tidal_track, spotify_track)

    if not strict_name:
        # La exclusión XOR (live/remix/instrumental/acoustic/edit/version)
        # o un nombre sin relación no puede impulsar una alta confianza:
        # cap bajo el umbral del branch fuzzy. Sin esto, "Song" matchearía
        # "Song (Live)" cuando artista y duración coinciden.
        name_score = min(name_score, config.unrelated_name_cap)

    score = (
        name_score * config.score_name_weight
        + artist_score * config.score_artist_weight
        + duration_score * config.score_duration_weight
    )
    if strict_name:
        score += config.strict_name_bonus
    if strict_artist:
        score += config.strict_artist_bonus
    if strict_duration:
        score += config.strict_duration_bonus
    if isrc_ok:
        score = 1.0

    return min(score, 1.0), {
        "name_score": name_score,
        "artist_score": artist_score,
        "duration_score": duration_score,
        "strict_name": strict_name,
        "strict_artist": strict_artist,
        "strict_duration": strict_duration,
        "isrc_ok": isrc_ok,
    }


def is_high_confidence_match(
    tidal_track: Any,
    spotify_track: dict,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> bool:
    """Boolean high-precision policy on top of :func:`match_confidence`."""
    score, details = match_confidence(tidal_track, spotify_track, config)
    if details["isrc_ok"]:
        return True
    if (
        details["strict_name"]
        and details["strict_artist"]
        and details["strict_duration"]
    ):
        return True
    return (
        score >= config.high_confidence_score
        and details["artist_score"] >= config.high_confidence_artist_score
        and details["duration_score"] >= config.high_confidence_duration_score
        and details["name_score"] >= config.high_confidence_name_score
    )


def match(
    tidal_track: Any,
    spotify_track: dict,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> bool:
    """Convenience wrapper used by the matcher cache."""
    if not spotify_track["id"]:
        return False
    return is_high_confidence_match(tidal_track, spotify_track, config)


def is_similar_album(
    spotify_album: dict,
    tidal_album: Any,
    threshold: float | None = None,
    config: MatchingConfig = DEFAULT_MATCHING_CONFIG,
) -> bool:
    """True if album titles are similar enough AND share at least one artist.

    ``threshold`` overrides ``config.similar_album_ratio`` when given.
    """
    if threshold is None:
        threshold = config.similar_album_ratio
    title_ok = (
        SequenceMatcher(
            None, simple(spotify_album["name"]), simple(tidal_album.name)
        ).ratio()
        >= threshold
    )
    return title_ok and artist_match(tidal_album, spotify_album, config)
