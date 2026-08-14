"""Shared sync pipeline skeleton: governed fan-out over source tracks.

The three sync services (Spotify → Tidal, YT Music → Tidal, Tidal → Tidal)
all need the same execution shape for their per-track work: run a worker
under a concurrency/rate policy, collect results in input order, isolate
per-track exceptions, stream progress, and support cooperative
cancellation. This module is that skeleton; the per-track workers stay in
the services (they differ per source).

Two governance modes:

* ``rate_limit`` set — an :class:`~spotify_to_tidal.infrastructure.
  rate_limiter.AsyncRateLimiter` is shared across workers; the worker is
  responsible for ``await limiter.acquire()`` (the Spotify search does
  this per phase, so the pacing is identical to the legacy inline loop).
* ``rate_limit=None`` — a plain semaphore caps in-flight workers at
  ``max_concurrency`` with no pacing (the YT analyze path relies on its
  own adaptive governor for pacing; the Tidal→Tidal copy relies on strict
  serialization).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from typing import Any, TypeVar

from ..infrastructure.rate_limiter import AsyncRateLimiter

__all__ = ["BatchCancelled", "run_governed_batch", "run_thread_batch"]

R = TypeVar("R")


class BatchCancelled(Exception):
    """Sentinel for items skipped because ``cancel_check`` turned true."""


async def run_governed_batch(
    items: Sequence[Any],
    worker: Callable[[Any, AsyncRateLimiter | None], Awaitable[R]],
    *,
    max_concurrency: int,
    rate_limit: int | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    on_result: Callable[[int, Any, int], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> list[Any]:
    """Run ``worker(item, limiter)`` over ``items`` and return results.

    * Results keep the input order regardless of completion order.
    * Per-item exceptions are captured in place — the batch never aborts.
    * ``progress_cb(done, total)`` fires every 5 completions and at the
      end (the cadence of the desktop-app PROGRESS contract).
    * ``on_result(idx, result, done_count)`` fires on every completion,
      in completion order — for callers that need live per-track results.
    * ``cancel_check()`` is consulted once per scheduled item; when it
      returns True, scheduling stops and the remaining items are marked
      with :class:`BatchCancelled` (scheduled workers still drain).
    """
    total = len(items)
    results: list[Any] = [None] * total

    if rate_limit is None:
        limiter: AsyncRateLimiter | None = None
        semaphore: asyncio.Semaphore | None = asyncio.Semaphore(max_concurrency)
    else:
        limiter = AsyncRateLimiter(max_concurrency=max_concurrency, rate_limit=rate_limit)
        semaphore = None

    async def _run(item: Any) -> Any:
        if semaphore is not None:
            async with semaphore:
                return await worker(item, limiter)
        return await worker(item, limiter)

    async with (limiter.run() if limiter is not None else nullcontext()):
        tasks: dict[asyncio.Task, int] = {}
        for idx, item in enumerate(items):
            if cancel_check is not None and cancel_check():
                for skipped in range(idx, total):
                    results[skipped] = BatchCancelled()
                break
            tasks[asyncio.create_task(_run(item))] = idx

        done = 0
        pending = set(tasks)
        while pending:
            finished, pending = await asyncio.wait(
                pending, return_when=asyncio.FIRST_COMPLETED
            )
            for fut in finished:
                idx = tasks[fut]
                try:
                    results[idx] = fut.result()
                except Exception as exc:  # noqa: BLE001
                    results[idx] = exc
                done += 1
                if on_result is not None:
                    on_result(idx, results[idx], done)
                if progress_cb is not None and (done % 5 == 0 or done == total):
                    progress_cb(done, total)

    return results


def run_thread_batch(
    items: Sequence[Any],
    worker: Callable[[Any, AsyncRateLimiter | None], Any],
    *,
    max_workers: int,
    on_result: Callable[[int, Any, int], None] | None = None,
) -> list[Any]:
    """Synchronous counterpart of :func:`run_governed_batch`.

    For callers whose workers are synchronous and already govern
    themselves (the YT Music analyze path: the adaptive request governor
    paces every Tidal call from inside the worker). Same contract as the
    async variant: results in input order, per-item exception isolation,
    ``on_result(idx, result, done_count)`` per completion. The worker
    receives ``(item, None)`` — there is no shared limiter here.
    """
    total = len(items)
    results: list[Any] = [None] * total
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_to_index = {
            pool.submit(worker, item, None): idx for idx, item in enumerate(items)
        }
        done = 0
        for fut in as_completed(future_to_index):
            idx = future_to_index[fut]
            try:
                results[idx] = fut.result()
            except Exception as exc:  # noqa: BLE001
                results[idx] = exc
            done += 1
            if on_result is not None:
                on_result(idx, results[idx], done)
    return results
