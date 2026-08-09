"""Micro-benchmarks to verify the perf wins of the optimisation pass.

These are NOT part of the regular test suite (they are slow and a bit
noisy). Run manually with::

    python -m benchmarks.run

Each scenario reports total time + per-op latency. Numbers vary
machine-to-machine but the *ratios* between "before" (legacy paths
re-implemented inline) and "after" should be stable.
"""

from __future__ import annotations

import statistics
import time
from contextlib import contextmanager
from types import SimpleNamespace

from spotify_to_tidal.domain.matching.spotify_tidal import (
    match,
    match_confidence,
)
from spotify_to_tidal.domain.matching.text import (
    _norm_tokens_tuple,
    canonicalize_text,
    compact_text,
    fuzzy_ratio,
    simple,
)
from spotify_to_tidal.domain.matching.ytmusic_tidal import (
    build_tidal_candidate_tokens,
    build_yt_context,
    score_candidate,
    score_candidate_with_context,
    score_candidate_with_tokens,
)
from spotify_to_tidal.infrastructure.cache import TrackMatchCache
from spotify_to_tidal.services.spotify_sync_service import (
    populate_track_match_cache,
)


@contextmanager
def _timer(label: str, samples: list[float] | None = None):
    t0 = time.perf_counter()
    yield
    elapsed = time.perf_counter() - t0
    if samples is not None:
        samples.append(elapsed)
    print(f"  {label:<55s} {elapsed*1000:>9.2f} ms")


def _reset_text_caches():
    for fn in (canonicalize_text, compact_text, fuzzy_ratio, simple, _norm_tokens_tuple):
        fn.cache_clear()


# ---------------------------------------------------------------------------
# 1. Text normalisation cache
# ---------------------------------------------------------------------------
def bench_text_caches() -> None:
    print("\n[1] Text normalisation (canonicalize_text + norm_tokens)")
    inputs = [f"Sample Track {i % 100}" for i in range(100_000)]

    _reset_text_caches()
    with _timer("100k canonicalize_text calls (cached)"):
        for s in inputs:
            canonicalize_text(s)

    print(f"      → cache_info: {canonicalize_text.cache_info()}")


# ---------------------------------------------------------------------------
# 2. populate_track_match_cache (O(N×M) → O(N+M))
# ---------------------------------------------------------------------------
def _td(track_id, name, artists, isrc, available=True):
    return SimpleNamespace(
        id=track_id, name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        isrc=isrc, duration=180, version="", available=available,
    )


def _sp(track_id, name, artists, isrc):
    return {
        "id": track_id, "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc},
        "duration_ms": 180_000, "track_number": 1,
        "album": {"name": "Album", "artists": [{"name": artists[0]}]},
    }


def bench_populate_cache() -> None:
    print("\n[2] populate_track_match_cache — 2 000 × 2 000 tracks (smaller for legacy fairness)")
    size = 2000
    spotify = [
        _sp(f"sp{i}", f"Track {i}", ["Artist"], isrc=f"ISRC-{i}")
        for i in range(size)
    ]
    tidal = [
        _td(i, f"Track {i}", ["Artist"], isrc=f"ISRC-{i}") for i in range(size)
    ]

    # Legacy O(N×M) re-implemented in-line (the old `_populate_one_from_*`
    # loop with list-pop). Kept here ONLY for benchmarking — no longer
    # part of the codebase.
    def _legacy_populate():
        cache_legacy = TrackMatchCache()
        sp_left = list(spotify)
        td_left = list(tidal)
        for t in list(td_left):
            for idx, sp in list(enumerate(sp_left)):
                if t.available and match(t, sp):
                    cache_legacy.insert((sp["id"], t.id))
                    sp_left.pop(idx)
                    break
        for sp in list(sp_left):
            for idx, t in list(enumerate(td_left)):
                if t.available and match(t, sp):
                    cache_legacy.insert((sp["id"], t.id))
                    td_left.pop(idx)
                    break
        return cache_legacy

    with _timer(f"legacy O(N\u00d7M) (manual reproduction, n={size})"):
        legacy_cache = _legacy_populate()

    cache = TrackMatchCache()
    with _timer(f"indexed O(N+M) (current impl, n={size})"):
        populate_track_match_cache(spotify, tidal, cache)
    print(
        f"      → pairs created legacy={sum(1 for _ in legacy_cache._data)}, "
        f"indexed={sum(1 for _ in cache._data)} (must be equal)"
    )


# ---------------------------------------------------------------------------
# 3. score_candidate vs score_candidate_with_context (YT scoring)
# ---------------------------------------------------------------------------
def bench_score_candidate() -> None:
    print("\n[3] YT scorer: 200 YT tracks × 30 Tidal candidates each")
    yt_tracks = [
        ("Track Title " + str(i), ["Artist " + str(i % 10)], 200_000 + i)
        for i in range(200)
    ]
    # Same 30 candidates for every YT track (worst case for the legacy
    # implementation — every iteration re-tokenises the same YT side).
    cands = [
        SimpleNamespace(
            name=f"Cand {j}", artists=[SimpleNamespace(name=f"Artist {j}")],
            duration=200, version="",
        )
        for j in range(30)
    ]

    # Legacy path (re-tokenises YT side on every candidate)
    _reset_text_caches()
    with _timer("legacy score_candidate (no context reuse)"):
        for title, artists, dur in yt_tracks:
            for c in cands:
                score_candidate(c, title, artists, dur)

    # Optimised path (context built once per YT track)
    _reset_text_caches()
    with _timer("context-reuse score_candidate_with_context"):
        for title, artists, dur in yt_tracks:
            ctx = build_yt_context(title, artists, dur)
            for c in cands:
                score_candidate_with_context(c, ctx)

    # Hot path: both YT context AND Tidal tokens built once.
    _reset_text_caches()
    with _timer("hot-path score_candidate_with_tokens"):
        for title, artists, dur in yt_tracks:
            ctx = build_yt_context(title, artists, dur)
            tds = [build_tidal_candidate_tokens(c) for c in cands]
            for td in tds:
                score_candidate_with_tokens(td, ctx)

    # ---------------------------------------------------------------------------
    # 4b. Realistic multi-query workload (dedup + early-exit)
    # ---------------------------------------------------------------------------
    print("\n[3b] YT scorer: 200 YT tracks × 4 queries each, with overlap")
    import random as _r
    _r.seed(0)
    real = SimpleNamespace(
        id=1, name="Stole the Show", duration=223, version="",
        artists=[SimpleNamespace(name="Kygo"), SimpleNamespace(name="Parson James")],
    )
    pool = [real] + [
        SimpleNamespace(
            id=10 + i, name=f"Decoy {i}", duration=200 + i, version="",
            artists=[SimpleNamespace(name=f"Artist {i}")],
        )
        for i in range(30)
    ]
    # Each YT track fires 4 queries, each returning 8 tracks drawn from
    # the pool — so the same Tidal track is returned by multiple queries.
    # The hot path: dedup by id + early-exit on first high-score match.
    _reset_text_caches()
    with _timer("hot-path with dedup + early-exit"):
        for title, artists, dur in yt_tracks:
            ctx = build_yt_context(title, artists, dur)
            seen: set = set()
            found = False
            for _q in range(4):
                if found:
                    break
                for t in _r.sample(pool, 8):
                    if t.id in seen:
                        continue
                    seen.add(t.id)
                    td = build_tidal_candidate_tokens(t)
                    s = score_candidate_with_tokens(td, ctx)
                    if s >= 20.0:  # SCORE_THRESHOLD-ish
                        found = True
                        break

    # Naive baseline: no dedup, no early-exit, score every returned track.
    _reset_text_caches()
    with _timer("naive (no dedup, no early-exit)"):
        for title, artists, dur in yt_tracks:
            ctx = build_yt_context(title, artists, dur)
            for _q in range(4):
                for t in _r.sample(pool, 8):
                    td = build_tidal_candidate_tokens(t)
                    score_candidate_with_tokens(td, ctx)

    # ---------------------------------------------------------------------------
    # 5. Query-pool overhead: per-call pool vs shared pool
    # ---------------------------------------------------------------------------
    print("\n[5] Query pool overhead: 200 calls to _run_queries_stream")
    from concurrent.futures import ThreadPoolExecutor
    from spotify_to_tidal.providers.ytmusic.search import _run_queries_stream

    def _fake_search(_session, q, limit=8):
        # No real network: each call returns immediately. The cost
        # being measured is the pool create/destroy + thread startup
        # overhead, not the work.
        return []

    session = SimpleNamespace()

    # Per-call ephemeral pool (the OLD path — recreated for every
    # search_tidal_candidates call inside the analyze)
    _reset_text_caches()
    with _timer("per-call ephemeral pool (4 workers × 200)"):
        for i in range(200):
            qs = [f"q{i}-{j}" for j in range(4)]
            workers = min(4, len(qs))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(_fake_search, session, q) for q in qs]
                for f in futs:
                    f.result()

    # Shared pool (the NEW path — module-level singleton reused)
    from spotify_to_tidal.providers.ytmusic.search import _get_shared_query_pool
    # Pre-warm so the first call doesn't pay the lazy-init cost
    _get_shared_query_pool()
    _reset_text_caches()
    with _timer("shared pool (1× init + 200 calls)"):
        for i in range(200):
            qs = [f"q{i}-{j}" for j in range(4)]
            # Use the public stream entry point
            _run_queries_stream(
                session, qs, limit=8,
                on_results=lambda tracks: None,
            )


# ---------------------------------------------------------------------------
# 4. match_confidence with repeated comparisons (fuzzy_ratio cache wins)
# ---------------------------------------------------------------------------
def bench_match_confidence_repeat() -> None:
    print("\n[4] match_confidence: 50 Spotify tracks × 30 Tidal candidates")
    td_cands = [
        SimpleNamespace(
            name=f"Track {i}", artists=[SimpleNamespace(name="Artist")],
            duration=180, version="", isrc=f"ISRC-{i}",
        )
        for i in range(30)
    ]
    sp_tracks = [
        {
            "id": f"sp{i}", "name": f"Track {i}",
            "artists": [{"name": "Artist"}],
            "external_ids": {"isrc": f"ISRC-{i}"},
            "duration_ms": 180_000,
        }
        for i in range(50)
    ]

    _reset_text_caches()
    samples: list[float] = []
    with _timer("50 × 30 match_confidence calls"):
        for sp in sp_tracks:
            for td in td_cands:
                match_confidence(td, sp)
    print(
        f"      → canonicalize cache: {canonicalize_text.cache_info()}"
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    print("=== spotify_to_tidal performance benchmarks ===")
    bench_text_caches()
    bench_populate_cache()
    bench_score_candidate()
    bench_match_confidence_repeat()
    print("\nDone.")


if __name__ == "__main__":
    main()
