"""Shared multi-query candidate search for the destination sync services.

The "to Spotify" and "to YT Music" routes both match a source track by
issuing the prioritised query set (reused from the YT → Tidal matcher)
against the destination's search endpoint and keeping the best scoring
candidate. This module is that loop; the per-destination search function
(the part that closes over the destination client and converts raw
results into :class:`TrackTokens`) stays in the service.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from ..domain.matching.generic import pick_best_candidate
from ..domain.matching.track_tokens import TrackTokens
from ..domain.matching.ytmusic_tidal import build_query_set

__all__ = ["find_best_candidate"]


async def find_best_candidate(
    source: TrackTokens,
    search: Callable[[str], Awaitable[list[TrackTokens]]],
    limiter: Any | None = None,
) -> TrackTokens | None:
    """Return the best candidate across all prioritised queries, or None.

    Every query is searched (no early exit) and the highest scoring
    candidate above the matcher threshold wins — the search endpoints
    used by the new routes are cheap enough that skipping a query risks
    losing the correct match. When a ``limiter`` (async rate limiter)
    is given, it is acquired before each search call.
    """
    queries = build_query_set(source.title, list(source.artists))
    best_score: float | None = None
    best: TrackTokens | None = None
    for query in queries:
        if limiter is not None:
            await limiter.acquire()
        candidates = await search(query)
        if not candidates:
            continue
        score, candidate = pick_best_candidate(source, candidates)
        if candidate is not None and (best_score is None or score > best_score):
            best_score = score
            best = candidate
    return best
