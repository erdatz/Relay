"""Tests for :class:`AsyncGovernor` — the async facade over the adaptive governor.

``AsyncGovernor`` gives async callers the same ``await governor.call(...)``
interface as :class:`AsyncRateLimiter`, so the service layer never forks on
which governance strategy is in use. The underlying sync governor keeps its
own retry / circuit-breaker behaviour; these tests pin the facade.
"""

import asyncio

from tidalapi.exceptions import TooManyRequests

from spotify_to_tidal.infrastructure.adaptive_request_governor import (
    AdaptiveRequestGovernor,
    AsyncGovernor,
)


class _FakeTime:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _governor(**kwargs) -> AdaptiveRequestGovernor:
    fake_time = _FakeTime()
    kwargs.setdefault("clock", fake_time.monotonic)
    kwargs.setdefault("sleep", fake_time.sleep)
    kwargs.setdefault("jitter", lambda _delay: 0.0)
    return AdaptiveRequestGovernor(**kwargs), fake_time


def test_async_governor_delegates_to_sync_governor() -> None:
    governor, _ = _governor()
    result = asyncio.run(AsyncGovernor(governor).call(lambda: "ok"))
    assert result == "ok"
    assert governor.snapshot()["requests"] == 1


def test_async_governor_retries_rate_limit_inside() -> None:
    """A 429 raised by the function is retried by the underlying governor."""
    governor, _ = _governor()
    calls = {"n": 0}

    def request() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise TooManyRequests(retry_after=1)
        return "ok"

    result = asyncio.run(AsyncGovernor(governor).call(request))
    assert result == "ok"
    assert calls["n"] == 2
    assert governor.snapshot()["retries"] == 1


def test_async_governor_exposes_wrapped_sync_governor() -> None:
    """The wrapped instance is reachable so sync consumers can unwrap it."""
    governor, _ = _governor()
    assert AsyncGovernor(governor).governor is governor
