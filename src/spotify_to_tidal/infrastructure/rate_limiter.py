"""Async rate limiters used by the Tidal search pipeline."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Protocol

log = logging.getLogger(__name__)


class _RateLimiter(Protocol):
    async def acquire(self) -> None: ...


class RequestGovernor(Protocol):
    """Async call interface shared by every request-governance strategy.

    The async rate limiter (:meth:`AsyncRateLimiter.call`) and the
    adaptive governor (wrapped in :class:`~spotify_to_tidal.infrastructure.
    adaptive_request_governor.AsyncGovernor`) both satisfy it, so async
    callers can govern Tidal calls without forking on the strategy.
    """

    async def call(self, function: Callable[..., Any], *args: Any, **kwargs: Any) -> Any: ...


class NullRateLimiter:
    """No-op rate limiter used by one-shot tools (e.g. reimport script)."""

    async def acquire(self) -> None:
        return None

    async def call(
        self, function: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        result = function(*args, **kwargs)
        if asyncio.iscoroutine(result):
            return await result
        return result


class AsyncRateLimiter:
    """Leaky-bucket rate limiter backed by an asyncio token bucket.

    ``max_concurrency`` caps how many permits can be held at once and
    ``rate_limit`` is the refill rate in permits per second; the bucket
    never exceeds ``max_concurrency``. The background refill task
    accumulates fractional tokens, so low rates (1-2 req/s) refill
    correctly and a refill tick can never over-release — unlike the
    legacy ``Semaphore`` + ``round()`` design, which deadlocked at low
    rates and died with ``ValueError`` mid-sync (killing the refill task
    and blocking every later ``acquire()`` forever).

    Usage::

        limiter = AsyncRateLimiter(max_concurrency=10, rate_limit=10)
        async with limiter.run():
            await asyncio.gather(*[worker(limiter) for _ in items])

    Inside the ``async with`` block, ``limiter.acquire()`` waits for a
    free slot and the background task continuously refills the bucket
    at ``rate_limit`` items per second.
    """

    # Refill tick: 50 ms. Plenty of precision for rate_limit >= 1; lower
    # rates accumulate across ticks without issue.
    _TICK_SECONDS = 0.05

    def __init__(self, max_concurrency: int = 10, rate_limit: int = 10) -> None:
        if max_concurrency <= 0 or rate_limit <= 0:
            raise ValueError("max_concurrency and rate_limit must be > 0")
        self.max_concurrency = max_concurrency
        self.rate_limit = rate_limit
        self._tokens = float(max_concurrency)
        self._condition = asyncio.Condition()
        self._refill_task: asyncio.Task | None = None

    async def acquire(self) -> None:
        async with self._condition:
            while self._tokens < 1.0:
                await self._condition.wait()
            self._tokens -= 1.0

    async def call(
        self, function: Callable[..., Any], *args: Any, **kwargs: Any
    ) -> Any:
        """Pace one call: acquire a permit, then run ``function``.

        Satisfies the :class:`RequestGovernor` interface so async callers
        can govern a call without knowing which strategy is in use. Both
        sync functions (the Tidal SDK methods) and coroutine functions
        are supported.
        """
        await self.acquire()
        result = function(*args, **kwargs)
        if asyncio.iscoroutine(result):
            return await result
        return result

    async def _refill(self) -> None:
        t0 = time.monotonic()
        try:
            while True:
                await asyncio.sleep(self._TICK_SECONDS)
                now = time.monotonic()
                dt = now - t0
                t0 = now
                async with self._condition:
                    self._tokens = min(
                        float(self.max_concurrency),
                        self._tokens + self.rate_limit * dt,
                    )
                    if self._tokens >= 1.0:
                        self._condition.notify_all()
        except asyncio.CancelledError:
            return
        except Exception:  # noqa: BLE001
            # El refill nunca debe morir en silencio: sin refill, todo
            # acquire() esperaria para siempre.
            log.error("Rate limiter refill task died", exc_info=True)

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
            try:
                await self._limiter._refill_task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001
                pass
            self._limiter._refill_task = None
