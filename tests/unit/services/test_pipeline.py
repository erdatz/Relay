"""Tests for :mod:`spotify_to_tidal.services.pipeline`.

``run_governed_batch`` is the shared execution skeleton the three sync
services use for their per-track fan-outs: ordered results, per-item
exception isolation, coarse progress (every 5 + final), a fine per-result
hook, optional rate limiting (``AsyncRateLimiter``) or a pure concurrency
cap (``rate_limit=None`` → semaphore), and cooperative cancellation.
"""

import asyncio

import pytest

from spotify_to_tidal.services import pipeline


def test_batch_preserves_input_order_regardless_of_completion():
    async def worker(item, limiter):
        await asyncio.sleep(0.005 * (8 - item))  # later items finish first
        return f"r{item}"

    results = asyncio.run(
        pipeline.run_governed_batch(
            list(range(8)), worker, max_concurrency=8, rate_limit=None
        )
    )
    assert results == [f"r{i}" for i in range(8)]


def test_batch_isolates_per_item_exceptions():
    async def worker(item, limiter):
        if item == 2:
            raise ValueError(f"boom {item}")
        return item * 2

    results = asyncio.run(
        pipeline.run_governed_batch(
            range(5), worker, max_concurrency=3, rate_limit=None
        )
    )
    assert results[0] == 0
    assert results[1] == 2
    assert isinstance(results[2], ValueError)
    assert results[3] == 6
    assert results[4] == 8


def test_batch_progress_cb_fires_every_five_and_final():
    """The coarse progress cadence the desktop-app contract relies on."""
    async def worker(item, limiter):
        return item

    calls = []
    asyncio.run(
        pipeline.run_governed_batch(
            range(12), worker, max_concurrency=4, rate_limit=None,
            progress_cb=lambda done, total: calls.append((done, total)),
        )
    )
    assert calls == [(5, 12), (10, 12), (12, 12)]


def test_batch_on_result_receives_each_completion():
    async def worker(item, limiter):
        await asyncio.sleep(0.001 * (5 - item))  # out-of-order completion
        return f"r{item}"

    seen = []
    asyncio.run(
        pipeline.run_governed_batch(
            range(5), worker, max_concurrency=5, rate_limit=None,
            on_result=lambda idx, result, done: seen.append((idx, result, done)),
        )
    )
    assert len(seen) == 5
    assert sorted(done for _, _, done in seen) == [1, 2, 3, 4, 5]
    assert {idx for idx, _, _ in seen} == set(range(5))
    by_idx = {idx: result for idx, result, _ in seen}
    assert by_idx == {i: f"r{i}" for i in range(5)}


def test_batch_cancel_stops_scheduling_and_marks_remaining():
    async def worker(item, limiter):
        await asyncio.sleep(0)
        return f"r{item}"

    checks = {"n": 0}

    def cancel_check() -> bool:
        checks["n"] += 1
        return checks["n"] >= 3

    results = asyncio.run(
        pipeline.run_governed_batch(
            range(5), worker, max_concurrency=2, rate_limit=None,
            cancel_check=cancel_check,
        )
    )
    assert results[0] == "r0"
    assert results[1] == "r1"
    assert all(isinstance(r, pipeline.BatchCancelled) for r in results[2:])


def test_batch_rate_limited_path_serializes_acquiring_workers():
    """With ``rate_limit`` set, pacing comes from the shared limiter the
    worker acquires — max one in flight when max_concurrency=1."""
    active = {"now": 0, "peak": 0}

    async def worker(item, limiter):
        await limiter.acquire()
        active["now"] += 1
        active["peak"] = max(active["peak"], active["now"])
        await asyncio.sleep(0)
        active["now"] -= 1
        return item

    results = asyncio.run(
        pipeline.run_governed_batch(
            range(4), worker, max_concurrency=1, rate_limit=10
        )
    )
    assert results == [0, 1, 2, 3]
    assert active["peak"] == 1


def test_batch_concurrency_only_mode_caps_in_flight():
    """``rate_limit=None`` still bounds concurrency (semaphore) — the
    safety property the YT analyze path relies on."""
    active = {"now": 0, "peak": 0}

    async def worker(item, limiter):
        active["now"] += 1
        active["peak"] = max(active["peak"], active["now"])
        await asyncio.sleep(0.005)
        active["now"] -= 1
        return item

    results = asyncio.run(
        pipeline.run_governed_batch(
            range(8), worker, max_concurrency=2, rate_limit=None
        )
    )
    assert results == list(range(8))
    assert active["peak"] == 2


def test_batch_passes_the_same_limiter_to_every_worker():
    seen = []

    async def worker(item, limiter):
        seen.append(limiter)
        return item

    asyncio.run(
        pipeline.run_governed_batch(range(2), worker, max_concurrency=2, rate_limit=10)
    )
    assert len(seen) == 2
    assert seen[0] is not None
    assert seen[0] is seen[1]


# --- run_thread_batch (sync variant, used by the YT analyze path) -----------


def test_thread_batch_preserves_order_and_isolates_exceptions():
    def worker(item, limiter):
        if item == 2:
            raise ValueError("boom")
        return item * 2

    results = pipeline.run_thread_batch(range(5), worker, max_workers=3)
    assert results[0] == 0
    assert results[1] == 2
    assert isinstance(results[2], ValueError)
    assert results[3] == 6
    assert results[4] == 8


def test_thread_batch_on_result_fires_per_completion():
    import time as _time

    def worker(item, limiter):
        _time.sleep(0.001 * (5 - item))  # out-of-order completion
        return f"r{item}"

    seen = []
    pipeline.run_thread_batch(
        range(5),
        worker,
        max_workers=5,
        on_result=lambda idx, result, done: seen.append((idx, result, done)),
    )
    assert len(seen) == 5
    assert sorted(done for _, _, done in seen) == [1, 2, 3, 4, 5]
    by_idx = {idx: result for idx, result, _ in seen}
    assert by_idx == {i: f"r{i}" for i in range(5)}
