"""Tests for :class:`AsyncRateLimiter` and :class:`NullRateLimiter`."""

import asyncio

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
