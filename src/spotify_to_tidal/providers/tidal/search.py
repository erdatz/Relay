"""Tidal search wrapper used by the Spotify → Tidal matching pipeline."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import tidalapi

from ...domain.matching.config import DEFAULT_MATCHING_CONFIG, MatchingConfig
from ...domain.matching.spotify_tidal import (
    duration_match,
    is_high_confidence_match,
    is_similar_album,
    match,
    match_confidence,
)
from ...domain.matching.text import canonicalize_text, compact_text, simple
from ...infrastructure.cache import MatchFailureDatabase

log = logging.getLogger(__name__)

__all__ = ["tidal_search"]


async def tidal_search(
    spotify_track: dict,
    rate_limiter,
    tidal_session: tidalapi.Session,
    failure_cache: MatchFailureDatabase | None = None,
    matching_config: MatchingConfig | None = None,
) -> tidalapi.Track | None:
    """Find the best Tidal match for ``spotify_track``.

    Strategy:

    1. Search by album+artist and try to grab the right track by index
       inside that album (ISRC-free fast-path).
    2. Fall back to a multi-query standalone-track search with fuzzy
       scoring.

    The optional :class:`MatchFailureDatabase` is updated on
    success/failure so subsequent runs can skip known dead ends.
    ``matching_config`` tunes the matching thresholds (defaults when
    ``None``).

    Performance: the Spotify-side derived strings (``simple``,
    ``canonicalize_text``, ``compact_text`` of the track name and
    primary artist) are computed **once** at the top and reused by the
    closure. The text helpers are also memoised with ``lru_cache`` so
    even cross-track repeats are O(1).
    """
    cfg = matching_config or DEFAULT_MATCHING_CONFIG
    # Pre-compute everything the inner closures need from the Spotify
    # track — these strings are reused inside every candidate scoring
    # pass below.
    sp_id = spotify_track["id"]
    sp_name = spotify_track["name"]
    primary_artist_name = spotify_track["artists"][0]["name"] if spotify_track["artists"] else ""
    track_name_simple = simple(sp_name)
    primary_artist_simple = simple(primary_artist_name)
    track_name_canon = canonicalize_text(track_name_simple)
    primary_artist_canon = canonicalize_text(primary_artist_simple)
    track_name_compact = compact_text(track_name_simple)

    def _search_album() -> tidalapi.Track | None:
        if not (
            "album" in spotify_track
            and "artists" in spotify_track["album"]
            and len(spotify_track["album"]["artists"])
        ):
            return None
        query = (
            simple(spotify_track["album"]["name"])
            + " "
            + simple(spotify_track["album"]["artists"][0]["name"])
        )
        album_result = tidal_session.search(query, models=[tidalapi.album.Album])
        for album in album_result["albums"]:
            if album.num_tracks >= spotify_track[
                "track_number"
            ] and is_similar_album(spotify_track["album"], album, config=cfg):
                album_tracks = album.tracks()
                if len(album_tracks) < spotify_track["track_number"]:
                    if len(album_tracks) == album.num_tracks:
                        log.warning(
                            "Inconsistent Tidal album %s (%s): num_tracks=%s "
                            "but tracks() returned %s; skipping album",
                            album.id,
                            getattr(album, "name", "?"),
                            album.num_tracks,
                            len(album_tracks),
                        )
                    continue
                track = album_tracks[spotify_track["track_number"] - 1]
                if match(track, spotify_track, config=cfg):
                    if failure_cache:
                        failure_cache.remove_match_failure(sp_id)
                    return track
        return None

    def _search_standalone() -> tidalapi.Track | None:
        def _collect(queries: list[str]) -> list[tidalapi.Track]:
            seen_ids: set[int] = set()
            out: list[tidalapi.Track] = []
            for q in [q for q in queries if q]:
                results = tidal_session.search(q, models=[tidalapi.media.Track])["tracks"]
                for t in results:
                    if t.id not in seen_ids:
                        seen_ids.add(t.id)
                        out.append(t)
            return out

        def _best_high_confidence(
            candidates: list[tidalapi.Track],
        ) -> tidalapi.Track | None:
            # Pre-filter with a loose duration tolerance (6s) so we don't
            # even compute match_confidence against clearly-wrong-length
            # candidates. The strict match_confidence() below then re-checks
            # with tolerance=4 inside is_high_confidence_match — a track
            # that slips past the 6s filter but fails the 4s check is still
            # rejected.
            filtered = [
                t for t in candidates if duration_match(t, spotify_track, tolerance=6)
            ]
            if not filtered:
                filtered = candidates
            best, best_score = None, 0.0
            for t in filtered:
                score, _ = match_confidence(t, spotify_track, config=cfg)
                if score > best_score:
                    best_score = score
                    best = t
            if best and is_high_confidence_match(best, spotify_track, config=cfg):
                return best
            return None

        # Fast path: 2 queries, both reuse pre-computed strings.
        fast_queries = [
            f"{track_name_simple} {primary_artist_simple}".strip(),
            f"{track_name_canon} {primary_artist_canon}".strip(),
        ]
        if (match_track := _best_high_confidence(_collect(fast_queries))):
            if failure_cache:
                failure_cache.remove_match_failure(sp_id)
            return match_track

        # Fallback: only triggered for difficult typography cases.
        fallback_queries: list[str] = []
        if track_name_compact != track_name_canon:
            fallback_queries.append(track_name_compact)
        fallback_queries.append(track_name_canon)
        fallback_queries.append(primary_artist_simple)

        if (match_track := _best_high_confidence(_collect(fallback_queries))):
            if failure_cache:
                failure_cache.remove_match_failure(sp_id)
            return match_track

        return None

    await rate_limiter.acquire()
    if (album_hit := await asyncio.to_thread(_search_album)):
        return album_hit
    await rate_limiter.acquire()
    if (track_hit := await asyncio.to_thread(_search_standalone)):
        return track_hit

    if failure_cache:
        failure_cache.cache_match_failure(sp_id)
    return None
