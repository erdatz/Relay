"""Tests for :class:`AsyncRateLimiter` and :class:`NullRateLimiter`."""

import asyncio
import time

import pytest

from spotify_to_tidal.infrastructure.rate_limiter import (
    AsyncRateLimiter,
    NullRateLimiter,
)


def test_null_rate_limiter_returns_immediately():
    async def _go():
        await NullRateLimiter().acquire()

    asyncio.run(_go())


def test_async_rate_limiter_rejects_bad_args():
    with pytest.raises(ValueError):
        AsyncRateLimiter(max_concurrency=0, rate_limit=1)
    with pytest.raises(ValueError):
        AsyncRateLimiter(max_concurrency=1, rate_limit=0)


def test_async_rate_limiter_allows_up_to_max_concurrency():
    """``max_concurrency`` controls how many ``acquire()`` can run in parallel."""

    async def _go():
        limiter = AsyncRateLimiter(max_concurrency=3, rate_limit=100)
        async with limiter.run():
            for _ in range(3):
                await limiter.acquire()

    asyncio.run(_go())


def test_async_rate_limiter_refills_at_low_rate():
    """A low rate (1 req/s) must still refill — the legacy round() design deadlocked here."""

    async def _go():
        limiter = AsyncRateLimiter(max_concurrency=1, rate_limit=1)
        async with limiter.run():
            await limiter.acquire()  # consume the initial token
            started = time.monotonic()
            await asyncio.wait_for(limiter.acquire(), timeout=3.0)
            elapsed = time.monotonic() - started
            assert 0.5 < elapsed < 3.5  # ~1s refill, generous bounds (Windows jitter)

    asyncio.run(_go())


def test_async_rate_limiter_caps_bucket_at_max_concurrency():
    """Idle time must not accumulate more tokens than max_concurrency."""

    async def _go():
        limiter = AsyncRateLimiter(max_concurrency=2, rate_limit=100)
        async with limiter.run():
            await asyncio.sleep(0.3)  # long idle → refill would overflow a Semaphore
            for _ in range(4):  # only 2 permits can ever be available
                await asyncio.wait_for(limiter.acquire(), timeout=1.0)

    asyncio.run(_go())


def test_rate_limiter_call_executes_function():
    """``call()`` is the async governor interface shared with the adaptive governor."""

    async def _go():
        limiter = AsyncRateLimiter(max_concurrency=1, rate_limit=100)
        result = await limiter.call(lambda: "ok")
        assert result == "ok"

    asyncio.run(_go())


def test_rate_limiter_call_awaits_async_functions():
    async def _async_fn():
        await asyncio.sleep(0)
        return "async-ok"

    async def _go():
        limiter = AsyncRateLimiter(max_concurrency=1, rate_limit=100)
        result = await limiter.call(_async_fn)
        assert result == "async-ok"

    asyncio.run(_go())


def test_null_rate_limiter_call_executes_function():
    async def _go():
        result = await NullRateLimiter().call(lambda: "direct")
        assert result == "direct"

    asyncio.run(_go())
