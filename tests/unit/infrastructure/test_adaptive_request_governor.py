"""Behavioral tests for the synchronous Tidal request governor."""

from __future__ import annotations

import threading
import time
from email.utils import formatdate
from unittest import mock

import pytest
import requests
from tidalapi.exceptions import TooManyRequests

from spotify_to_tidal.infrastructure.adaptive_request_governor import (
    AdaptiveRequestGovernor,
)


class _FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_429_pauses_every_retry_using_retry_after_and_reduces_rate() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=3,
        rate_limit=4,
        min_rate=1,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )
    call_times: list[float] = []

    def request() -> str:
        call_times.append(fake_time.now)
        if len(call_times) == 1:
            raise TooManyRequests(retry_after=7)
        return "ok"

    assert governor.call(request) == "ok"
    assert call_times == [0.0, 7.0]
    assert governor.snapshot()["current_rate"] == 2.0
    assert governor.snapshot()["rate_limited"] == 1
    assert governor.snapshot()["retries"] == 1


def test_exhausted_429_opens_circuit_for_independent_calls() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=2,
        rate_limit=4,
        max_retries=0,
        max_backoff=60,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )

    with pytest.raises(TooManyRequests):
        governor.call(
            lambda: (_ for _ in ()).throw(TooManyRequests(retry_after=120))
        )

    next_function = mock.Mock(return_value="next caller")
    with pytest.raises(TooManyRequests):
        governor.call(next_function)
    next_function.assert_not_called()
    # Retry-After is an upstream instruction, not an exponential-backoff hint:
    # it must not be truncated by the fallback max_backoff setting.
    assert governor.snapshot()["circuit_rejections"] == 1

    fake_time.now = 120.0
    assert governor.call(next_function) == "next caller"


def test_http_date_retry_after_is_honored() -> None:
    fake_time = _FakeTime()
    response = requests.Response()
    response.status_code = 429
    response.headers["Retry-After"] = formatdate(1_060, usegmt=True)
    error = requests.HTTPError("rate limited", response=response)
    governor = AdaptiveRequestGovernor(
        max_concurrency=1,
        rate_limit=4,
        max_retries=0,
        clock=fake_time.monotonic,
        wall_clock=lambda: 1_000,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )

    with pytest.raises(requests.HTTPError):
        governor.call(lambda: (_ for _ in ()).throw(error))
    with pytest.raises(TooManyRequests):
        governor.call(lambda: "too early")
    fake_time.now = 59.0
    with pytest.raises(TooManyRequests):
        governor.call(lambda: "still early")
    fake_time.now = 60.0
    assert governor.call(lambda: "next") == "next"


def test_concurrency_is_bounded_across_all_callers() -> None:
    governor = AdaptiveRequestGovernor(max_concurrency=3, rate_limit=1000)
    lock = threading.Lock()
    active = 0
    peak = 0

    def request() -> None:
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        try:
            time.sleep(0.02)
        finally:
            with lock:
                active -= 1

    threads = [threading.Thread(target=lambda: governor.call(request)) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert peak <= 3
    assert governor.snapshot()["requests"] == 12


def test_rate_recovers_gradually_after_sustained_success() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=2,
        rate_limit=4,
        min_rate=1,
        recovery_successes=2,
        recovery_step=0.5,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )
    first = True

    def request() -> str:
        nonlocal first
        if first:
            first = False
            raise TooManyRequests(retry_after=1)
        return "ok"

    assert governor.call(request) == "ok"
    assert governor.snapshot()["current_rate"] == 2.0
    governor.call(lambda: "ok")
    assert governor.snapshot()["current_rate"] == 2.5


def test_exhausted_rate_limit_is_raised_instead_of_becoming_a_false_miss() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=1,
        rate_limit=2,
        max_retries=2,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )

    with pytest.raises(TooManyRequests):
        governor.call(lambda: (_ for _ in ()).throw(TooManyRequests(retry_after=1)))

    assert governor.snapshot()["requests"] == 3
    assert governor.snapshot()["rate_limited"] == 3
    assert governor.snapshot()["retries"] == 2


def test_transient_connection_error_retries_without_reducing_rate() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=1,
        rate_limit=4,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )
    calls = 0

    def request() -> str:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise requests.ConnectionError("temporary disconnect")
        return "ok"

    assert governor.call(request) == "ok"
    assert calls == 2
    assert fake_time.sleeps == [1.0]
    assert governor.snapshot()["current_rate"] == 4.0
    assert governor.snapshot()["transient_errors"] == 1
    assert governor.snapshot()["retries"] == 1


def test_permanent_http_error_is_not_retried() -> None:
    fake_time = _FakeTime()
    governor = AdaptiveRequestGovernor(
        max_concurrency=1,
        rate_limit=4,
        clock=fake_time.monotonic,
        sleep=fake_time.sleep,
        jitter=lambda _delay: 0.0,
    )
    response = requests.Response()
    response.status_code = 401
    error = requests.HTTPError("unauthorized", response=response)

    with pytest.raises(requests.HTTPError):
        governor.call(lambda: (_ for _ in ()).throw(error))

    assert governor.snapshot()["requests"] == 1
    assert governor.snapshot()["retries"] == 0
    assert fake_time.sleeps == []
