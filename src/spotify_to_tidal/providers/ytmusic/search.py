"""Multi-pass Tidal search driven by the YT Music scorer.

The :func:`search_tidal_candidates` function is the bridge between
:mod:`spotify_to_tidal.domain.matching.ytmusic_tidal` (pure scoring) and
:mod:`tidalapi` (network). It issues a battery of queries with
increasing fallback aggressiveness and returns the candidates sorted by
score.

Performance
-----------
* The YT-side tokens are built **once** per call via
  :func:`build_yt_context` and reused for every Tidal candidate
  (instead of being rebuilt 30+ times like the legacy ``score_candidate``).
* The prioritised query batch is dispatched in parallel using a small
  ``ThreadPoolExecutor`` and consumed with ``as_completed`` so the
  moment a high-confidence candidate lands, the remaining in-flight
  queries are cancelled — most tracks match on the first or second
  query result, so this avoids ~50% of the network calls in the
  common case.
* Each fall-back strategy is skipped entirely if the previous one
  already produced a match above :data:`SCORE_THRESHOLD`.
* Strategy 4 (artist discography) is bounded: ``get_top_tracks`` +
  ``get_ep_singles`` run first (cheap + high-precision), and
  ``get_albums`` only fires if neither produced a high-confidence
  match. ``get_albums`` is also capped to the first N albums to keep
  the worst-case bounded.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import tidalapi

from ...domain.matching.text import norm_tokens
from ...domain.matching.ytmusic_tidal import (
    SCORE_THRESHOLD,
    build_query_set,
    build_tidal_candidate_tokens,
    build_yt_context,
    clean_artist_prefix_from_title,
    clean_title_for_search,
    score_candidate_with_tokens,
)
from .playlists import yt_artist_names, yt_duration_ms

__all__ = ["search_tidal_candidates", "SearchStats", "StrategyTelemetry"]

log = logging.getLogger(__name__)


@dataclass
class StrategyTelemetry:
    """Per-strategy call counts for one YT track's search.

    Set by :func:`search_tidal_candidates` on the ``telemetry`` kwarg.
    Useful to figure out which strategies actually fire and contribute
    matches during a real-world sync — e.g. to decide whether Strategy
    3 is worth keeping, or whether the album cap in Strategy 4 is
    discarding real matches.
    """

    strategy_1_2_queries: int = 0
    """Number of queries issued for the prioritised query set."""

    strategy_1_2_candidates: int = 0
    """Tidal tracks returned (deduplicated) from the prioritised set."""

    strategy_1_2_matched: bool = False
    """True if a high-confidence match was found in Strategy 1+2."""

    strategy_3_queries: int = 0
    strategy_3_candidates: int = 0
    strategy_3_matched: bool = False

    strategy_4_queries: int = 0
    """Artist search calls issued in the discography fallback."""

    strategy_4_top_tracks: int = 0
    strategy_4_ep_singles: int = 0
    strategy_4_albums_scanned: int = 0
    strategy_4_albums_total: int = 0
    strategy_4_candidates: int = 0
    strategy_4_matched: bool = False

    duplicate_candidates: int = 0
    """Tidal tracks returned by a query that were already seen."""

    search_errors: int = 0
    """Network failures during Tidal search, so callers avoid
    negative caching on outages."""


@dataclass
class SearchStats:
    """Aggregate telemetry across a batch of YT tracks.

    Returned by :func:`search_tidal_candidates` when ``stats`` is a
    pre-allocated instance (the caller merges per-track telemetry into
    a playlist-level one). When stats is None, the function works as
    before — no overhead, no behaviour change.
    """

    tracks_searched: int = 0
    tracks_matched: int = 0
    by_strategy: dict[str, int] = field(default_factory=dict)
    """Strategy name -> number of tracks it produced the first match for."""
    duplicates_skipped: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    """Serialises counter updates (worker threads mutate this object)."""

    def _bump(self, key: str) -> None:
        with self._lock:
            setattr(self, key, getattr(self, key) + 1)

    def _bump_strategy(self, key: str) -> None:
        with self._lock:
            self.by_strategy[key] = self.by_strategy.get(key, 0) + 1


# Generic publisher channels that should NOT trigger an artist-based fallback
# (they would generate a huge amount of unrelated noise).
_IGNORED_PUBLISHERS = frozenset(
    {
        "sound",
        "retro music",
        "chocolateginger",
        "autumn child",
        "get the sound",
    }
)

# Concurrency for the prioritised query batch. Tidal returns each search
# very quickly (<500 ms) but the queries are independent, so even modest
# parallelism collapses serial latency. We cap it to avoid hammering
# the API and to stay well below Tidal's per-second rate limit.
_QUERY_WORKERS = 4

# Hard cap on how many albums we scan per artist in Strategy 4. Without
# this, ``artist.get_albums()`` can return 50+ entries × ~12 tracks each
# = 600+ scored decoys per artist for very prolific producers. The
# top-K (popularity-sorted by the Tidal API) albums are virtually always
# where the real match lives.
_MAX_ALBUMS_PER_ARTIST = 8

# Module-level shared pool for query dispatch. Each call to
# ``_run_queries_stream`` used to create+destroy its own
# ``ThreadPoolExecutor``, paying the thread-startup cost (≈1-2 ms/thread
# × 4 threads × 200 tracks = 800-1600 ms of pure overhead) on every
# ``analyze``. Reusing a single pool amortises that cost to one round of
# thread startups. The pool size is set to ``_QUERY_WORKERS * 4`` so up
# to 4 tracks' query batches can be in flight at once — same effective
# parallelism as the per-track pools, minus the create/destroy churn.
_SHARED_POOL_WORKERS = _QUERY_WORKERS * 4
_shared_query_pool: ThreadPoolExecutor | None = None


def _get_shared_query_pool() -> ThreadPoolExecutor:
    """Return the process-wide query pool, creating it on first use."""
    global _shared_query_pool
    if _shared_query_pool is None:
        _shared_query_pool = ThreadPoolExecutor(
            max_workers=_SHARED_POOL_WORKERS,
            thread_name_prefix="ytmusic-query",
        )
    return _shared_query_pool


def _search_tidal_for(
    tidal_session, query: str, limit: int = 8, telemetry=None
) -> list:
    """Run a single Tidal search, retrying transient failures.

    Returns the track list, or ``[]`` when the query genuinely yields
    nothing. On persistent network failure the error is counted on
    ``telemetry.search_errors`` (when provided) so callers can avoid
    writing negative cache entries for what may be an outage.
    """
    for attempt in range(3):
        try:
            results = tidal_session.search(
                query, models=[tidalapi.media.Track], limit=limit
            )
            return list(results.get("tracks") or [])
        except Exception as e:  # noqa: BLE001
            if attempt < 2:
                log.warning(
                    "tidal search failed for %r (attempt %d): %s",
                    query,
                    attempt + 1,
                    e,
                )
                time.sleep(1 + attempt)
            else:
                log.warning("tidal search failed for %r: %s", query, e)
                if telemetry is not None:
                    telemetry.search_errors += 1
                return []
    return []


def _run_queries_stream(
    tidal_session,
    queries: list[str],
    limit: int,
    on_results,
    *,
    on_track=None,
    telemetry=None,
) -> None:
    """Run all queries in parallel, streaming results as they arrive.

    ``on_results(tracks_list)`` is invoked once per completed query with
    the list of Tidal tracks it returned. The whole point is to give
    the caller the chance to *cancel* the remaining in-flight queries
    (by throwing ``StopIteration`` out of ``on_results``) the moment a
    high-confidence match is found.

    Uses the module-level shared pool — see :func:`_get_shared_query_pool`.
    Cancellation semantics:

    * ``Future.cancel()`` is a no-op for futures already running, so
      queries that have started a Tidal HTTP request will complete
      even after we signal stop. Their results are discarded by the
      ``on_results`` callback (which short-circuits on a met threshold).
    * ``Future.cancel()`` succeeds for any future still queued in the
      pool, saving the HTTP round-trip entirely. The track's other
      queries (and any that follow on the same track) are the main
      beneficiary.
    """
    if not queries:
        return
    pool = _get_shared_query_pool()
    futures: dict[Future, str] = {
        pool.submit(_search_tidal_for, tidal_session, q, limit, telemetry): q
        for q in queries
    }
    try:
        for fut in as_completed(futures):
            try:
                tracks = fut.result()
            except Exception as e:  # noqa: BLE001
                log.warning("query %r failed: %s", futures[fut], e)
                tracks = []
            on_results(tracks)
    finally:
        # Cancel any in-flight query whose result we don't need.
        # PENDING futures are cancelled cleanly; RUNNING ones will
        # complete but their results are ignored.
        for fut in futures:
            if not fut.done():
                fut.cancel()


def _score_into(
    candidates: dict[int, tuple[float, Any]],
    tracks: list,
    ctx,
    *,
    max_to_score: int | None = None,
) -> int:
    """Score new candidates from ``tracks``. Returns the new max score.

    Skips ids already in ``candidates`` (cheap set lookup BEFORE
    building the expensive TidalCandidateTokens). Caps the work via
    ``max_to_score`` so the caller can short-circuit (used during
    streaming to drop the batch once a match is found).
    """
    if max_to_score is not None and max_to_score <= 0:
        return max((s for s, _ in candidates.values()), default=float("-inf"))
    current_max = max((s for s, _ in candidates.values()), default=float("-inf"))
    for t in tracks:
        if max_to_score is not None and max_to_score <= 0:
            break
        if max_to_score is not None:
            max_to_score -= 1
        tid = getattr(t, "id", None)
        if tid is None or tid in candidates:
            continue
        # Tidal tokens are built ONCE per candidate and reused for
        # all the per-section norm_tokens / clean_title work below.
        # The legacy scorer rebuilt them on every call (4+ norm_tokens
        # per candidate + 2 clean_title_for_search + 1
        # clean_artist_prefix_from_title), which was the dominant
        # per-candidate CPU cost in benchmarks.
        td = build_tidal_candidate_tokens(t)
        score = score_candidate_with_tokens(td, ctx)
        if score > float("-inf"):
            candidates[tid] = (score, t)
            if score > current_max:
                current_max = score
    return current_max


def search_tidal_candidates(
    tidal_session,
    yt_track: dict,
    *,
    telemetry: StrategyTelemetry | None = None,
    stats: SearchStats | None = None,
) -> list[tuple[float, Any]]:
    """Run multiple search strategies and return scored candidates.

    Returns ``[(score, tidal_track), …]`` sorted by score descending.
    Each strategy stops adding fallbacks as soon as it finds at least
    one candidate above :data:`SCORE_THRESHOLD`.

    Pass ``telemetry`` to get per-strategy call counts. Pass ``stats``
    to aggregate them across many calls. Both are no-ops when ``None``.
    """
    yt_title = yt_track.get("title", "")
    yt_artists = yt_artist_names(yt_track) or [""]
    yt_dur = yt_duration_ms(yt_track)
    ctx = build_yt_context(yt_title, yt_artists, yt_dur)

    clean_title = clean_title_for_search(yt_title)
    clean_title_no_artist = clean_artist_prefix_from_title(clean_title, yt_artists)

    candidates: dict[int, tuple[float, Any]] = {}

    if stats is not None:
        stats._bump("tracks_searched")

    def _max_score() -> float:
        return max((s for s, _ in candidates.values()), default=float("-inf"))

    # --- Strategy 1+2: prioritised query set (stream, early-exit) -----------
    queries = build_query_set(yt_title, yt_artists)
    if queries:
        if telemetry is not None:
            telemetry.strategy_1_2_queries = len(queries)
        before = len(candidates)

        def _on_query_result(tracks: list) -> None:
            if _max_score() >= SCORE_THRESHOLD:
                return
            _score_into(candidates, tracks, ctx)

        _run_queries_stream(
            tidal_session,
            queries,
            limit=8,
            on_results=_on_query_result,
            telemetry=telemetry,
        )

        if telemetry is not None:
            telemetry.strategy_1_2_candidates = max(0, len(candidates) - before)
        if _max_score() >= SCORE_THRESHOLD:
            if telemetry is not None:
                telemetry.strategy_1_2_matched = True
            if stats is not None:
                stats._bump("tracks_matched")
                stats._bump_strategy("1+2")
            return sorted(candidates.values(), key=lambda pair: -pair[0])

    # --- Strategy 3: title-only fallback (stream, early-exit) ---------------
    if _max_score() < SCORE_THRESHOLD:
        title_queries: list[str] = []
        for q in (clean_title_no_artist, clean_title, yt_title):
            if q and q not in title_queries:
                title_queries.append(q)
        if title_queries:
            if telemetry is not None:
                telemetry.strategy_3_queries = len(title_queries)
            before = len(candidates)

            def _on_title_result(tracks: list) -> None:
                if _max_score() >= SCORE_THRESHOLD:
                    return
                _score_into(candidates, tracks, ctx)

            _run_queries_stream(
                tidal_session,
                title_queries,
                limit=5,
                on_results=_on_title_result,
                telemetry=telemetry,
            )
            if telemetry is not None:
                telemetry.strategy_3_candidates = max(0, len(candidates) - before)
            if _max_score() >= SCORE_THRESHOLD:
                if telemetry is not None:
                    telemetry.strategy_3_matched = True
                if stats is not None:
                    stats._bump("tracks_matched")
                    stats._bump_strategy("3")
                return sorted(candidates.values(), key=lambda pair: -pair[0])

    # --- Strategy 4: artist discography fallback ----------------------------
    if _max_score() < SCORE_THRESHOLD:
        for yt_art in yt_artists:
            if not yt_art or yt_art.lower() in _IGNORED_PUBLISHERS:
                continue
            try:
                search_res = tidal_session.search(
                    yt_art, models=[tidalapi.Artist], limit=3
                )
                if telemetry is not None:
                    telemetry.strategy_4_queries += 1
                artists = search_res.get("artists") or []
                for artist in artists:
                    if not artist.name:
                        continue
                    art_name_toks = frozenset(norm_tokens(artist.name.lower()))
                    yt_art_toks = frozenset(norm_tokens(yt_art.lower()))
                    if not art_name_toks or not yt_art_toks or not (art_name_toks & yt_art_toks):
                        continue

                    # Phase 1: top tracks + EP singles (cheap, high precision).
                    artist_tracks: list = []
                    try:
                        top = artist.get_top_tracks() or []
                        if telemetry is not None:
                            telemetry.strategy_4_top_tracks += len(top)
                        artist_tracks.extend(top)
                    except Exception as e:  # noqa: BLE001
                        log.warning("get_top_tracks failed for %r: %s", artist.name, e)
                    try:
                        eps = artist.get_ep_singles() or []
                        if telemetry is not None:
                            telemetry.strategy_4_ep_singles += len(eps)
                        for ep in eps:
                            artist_tracks.extend(ep.tracks() or [])
                    except Exception as e:  # noqa: BLE001
                        log.warning("get_ep_singles failed for %r: %s", artist.name, e)

                    before = len(candidates)
                    _score_into(candidates, artist_tracks, ctx)
                    if telemetry is not None:
                        telemetry.strategy_4_candidates += max(0, len(candidates) - before)
                    if _max_score() >= SCORE_THRESHOLD:
                        if telemetry is not None:
                            telemetry.strategy_4_matched = True
                        if stats is not None:
                            stats._bump("tracks_matched")
                            stats._bump_strategy("4")
                        return sorted(candidates.values(), key=lambda pair: -pair[0])

                    # Phase 2: top-N albums only. ``get_albums()`` is
                    # unbounded on the Tidal side and can return 50+
                    # albums for prolific artists — each one adds a
                    # ``tracks()`` call. Capping to the first N
                    # (popularity-sorted by the Tidal API) keeps the
                    # worst case bounded.
                    try:
                        all_albums = list(artist.get_albums() or [])
                    except Exception as e:  # noqa: BLE001
                        log.warning("get_albums failed for %r: %s", artist.name, e)
                        all_albums = []
                    if telemetry is not None:
                        telemetry.strategy_4_albums_total += len(all_albums)
                    albums = all_albums[:_MAX_ALBUMS_PER_ARTIST]
                    if telemetry is not None:
                        telemetry.strategy_4_albums_scanned += len(albums)

                    album_tracks: list = []
                    for alb in albums:
                        try:
                            album_tracks.extend(alb.tracks() or [])
                        except Exception as e:  # noqa: BLE001
                            log.warning("album.tracks() failed for %r: %s", alb.name, e)
                    before = len(candidates)
                    _score_into(candidates, album_tracks, ctx)
                    if telemetry is not None:
                        telemetry.strategy_4_candidates += max(
                            0, len(candidates) - before
                        )
                    if _max_score() >= SCORE_THRESHOLD:
                        if telemetry is not None:
                            telemetry.strategy_4_matched = True
                        if stats is not None:
                            stats._bump("tracks_matched")
                            stats._bump_strategy("4")
                        return sorted(candidates.values(), key=lambda pair: -pair[0])
            except Exception as e:  # noqa: BLE001
                log.warning("artist discography search failed for %r: %s", yt_art, e)

    return sorted(candidates.values(), key=lambda pair: -pair[0])
