"""Async rate limiters used by the Tidal search pipeline."""

from __future__ import annotations

import asyncio
import datetime
from typing import Protocol


class _RateLimiter(Protocol):
    async def acquire(self) -> None: ...


class NullRateLimiter:
    """No-op rate limiter used by one-shot tools (e.g. reimport script)."""

    async def acquire(self) -> None:
        return None


class AsyncRateLimiter:
    """Leaky-bucket rate limiter built on top of :class:`asyncio.Semaphore`.

    Usage::

        limiter = AsyncRateLimiter(max_concurrency=10, rate_limit=10)
        async with limiter.run():
            await asyncio.gather(*[worker(limiter) for _ in items])

    Inside the ``async with`` block, ``limiter.acquire()`` waits for a
    free slot and the background task continuously refills the bucket
    at ``rate_limit`` items per second.
    """

    def __init__(self, max_concurrency: int = 10, rate_limit: int = 10) -> None:
        if max_concurrency <= 0 or rate_limit <= 0:
            raise ValueError("max_concurrency and rate_limit must be > 0")
        self.max_concurrency = max_concurrency
        self.rate_limit = rate_limit
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._refill_task: asyncio.Task | None = None

    async def acquire(self) -> None:
        await self._semaphore.acquire()

    async def _refill(self) -> None:
        sleep_time = self.max_concurrency / self.rate_limit / 4
        t0 = datetime.datetime.now()
        try:
            while True:
                await asyncio.sleep(sleep_time)
                t = datetime.datetime.now()
                dt = (t - t0).total_seconds()
                new_items = round(self.rate_limit * dt)
                t0 = t
                for _ in range(new_items):
                    self._semaphore.release()
        except asyncio.CancelledError:
            return

    def run(self) -> "_LimiterContext":
        return _LimiterContext(self)


class _LimiterContext:
    def __init__(self, limiter: AsyncRateLimiter) -> None:
        self._limiter = limiter

    async def __aenter__(self) -> AsyncRateLimiter:
        self._limiter._refill_task = asyncio.create_task(self._limiter._refill())
        return self._limiter

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._limiter._refill_task is not None:
            self._limiter._refill_task.cancel()
            self._limiter._refill_task = None
