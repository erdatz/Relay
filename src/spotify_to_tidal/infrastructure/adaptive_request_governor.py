"""Thread-safe adaptive governor for Tidal HTTP calls.

YouTube matching is synchronous and fans work out through thread pools, so the
async limiter used by the Spotify pipeline cannot protect it.  This governor
combines an evenly-spaced rate limit, a global in-flight cap and shared 429
cooldown/recovery state.
"""

from __future__ import annotations

import logging
import math
import random
import threading
import time
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from typing import Any, ParamSpec, TypeVar

import requests
from tidalapi.exceptions import TooManyRequests

__all__ = ["AdaptiveRequestGovernor"]

log = logging.getLogger(__name__)

P = ParamSpec("P")
R = TypeVar("R")

_RETRYABLE_HTTP_STATUS = frozenset({429, 500, 502, 503, 504})


class AdaptiveRequestGovernor:
    """Coordinate every Tidal request made by one synchronization.

    Requests are spaced using a leaky-bucket schedule.  A 429 halves the
    current rate and moves a process-wide cooldown forward; successful calls
    recover additively up to the configured ceiling.
    """

    def __init__(
        self,
        *,
        max_concurrency: int = 4,
        rate_limit: float = 4.0,
        min_rate: float = 1.0,
        max_retries: int = 4,
        recovery_successes: int = 20,
        recovery_step: float = 0.5,
        max_backoff: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[float], float] | None = None,
    ) -> None:
        if max_concurrency <= 0:
            raise ValueError("max_concurrency must be > 0")
        if rate_limit <= 0 or min_rate <= 0:
            raise ValueError("rate_limit and min_rate must be > 0")
        if min_rate > rate_limit:
            raise ValueError("min_rate cannot exceed rate_limit")
        if max_retries < 0 or recovery_successes <= 0 or recovery_step <= 0:
            raise ValueError("retry and recovery settings must be positive")

        self.max_concurrency = int(max_concurrency)
        self.max_rate = float(rate_limit)
        self.min_rate = float(min_rate)
        self.max_retries = int(max_retries)
        self.recovery_successes = int(recovery_successes)
        self.recovery_step = float(recovery_step)
        self.max_backoff = float(max_backoff)

        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._jitter = jitter or (
            lambda delay: random.uniform(0.0, min(1.0, delay * 0.25))
        )
        self._semaphore = threading.BoundedSemaphore(self.max_concurrency)
        self._state_lock = threading.Lock()
        self._current_rate = self.max_rate
        self._next_request_at = self._clock()
        self._cooldown_until = self._next_request_at
        self._circuit_open_until = self._next_request_at
        self._successes_since_limit = 0
        self._requests = 0
        self._rate_limited = 0
        self._transient_errors = 0
        self._circuit_rejections = 0
        self._retries = 0

    def _raise_if_circuit_open_locked(self, now: float) -> None:
        if now >= self._circuit_open_until:
            return
        self._circuit_rejections += 1
        remaining = max(1, math.ceil(self._circuit_open_until - now))
        raise TooManyRequests(retry_after=remaining)

    def _open_circuit(self) -> None:
        with self._state_lock:
            self._circuit_open_until = max(
                self._circuit_open_until,
                self._cooldown_until,
            )

    def _wait_for_turn(self) -> None:
        while True:
            with self._state_lock:
                now = self._clock()
                self._raise_if_circuit_open_locked(now)
                eligible_at = max(self._next_request_at, self._cooldown_until)
                delay = eligible_at - now
                if delay <= 0:
                    self._next_request_at = now + (1.0 / self._current_rate)
                    return
            self._sleep(delay)

    def _record_success(self) -> None:
        with self._state_lock:
            self._successes_since_limit += 1
            if (
                self._current_rate < self.max_rate
                and self._successes_since_limit >= self.recovery_successes
            ):
                self._current_rate = min(
                    self.max_rate, self._current_rate + self.recovery_step
                )
                self._successes_since_limit = 0

    def _retry_after(self, error: Exception) -> float:
        value = getattr(error, "retry_after", None)
        if value is None:
            response = getattr(error, "response", None)
            headers = getattr(response, "headers", None)
            value = headers.get("Retry-After") if headers else None
        try:
            return float(value)
        except (TypeError, ValueError):
            try:
                retry_at = parsedate_to_datetime(str(value)).timestamp()
            except (TypeError, ValueError, OverflowError):
                return -1.0
            return max(0.0, retry_at - self._wall_clock())

    @staticmethod
    def _is_retryable_request_error(error: requests.RequestException) -> bool:
        response = getattr(error, "response", None)
        if response is None:
            return True
        return response.status_code in _RETRYABLE_HTTP_STATUS

    def _retry_delay(self, error: Exception, attempt: int) -> float:
        retry_after = self._retry_after(error)
        if retry_after > 0:
            # Retry-After is an upstream instruction and must not be truncated
            # by the fallback exponential-backoff ceiling.
            return retry_after + max(0.0, self._jitter(retry_after))
        base_delay = min(float(2**attempt), self.max_backoff)
        return min(
            base_delay + max(0.0, self._jitter(base_delay)),
            self.max_backoff,
        )

    def _record_rate_limit(self, error: Exception, attempt: int) -> float:
        delay = self._retry_delay(error, attempt)
        with self._state_lock:
            old_rate = self._current_rate
            self._current_rate = max(self.min_rate, self._current_rate * 0.5)
            self._cooldown_until = max(
                self._cooldown_until, self._clock() + delay
            )
            self._successes_since_limit = 0
            self._rate_limited += 1
            new_rate = self._current_rate
        log.warning(
            "Tidal rate limit: global cooldown %.1fs, rate %.1f -> %.1f req/s",
            delay,
            old_rate,
            new_rate,
        )
        return delay

    def _record_transient_error(self, error: Exception, attempt: int) -> float:
        delay = self._retry_delay(error, attempt)
        with self._state_lock:
            self._cooldown_until = max(self._cooldown_until, self._clock() + delay)
            self._transient_errors += 1
        log.warning(
            "Transient Tidal error: global cooldown %.1fs (%s)",
            delay,
            error,
        )
        return delay

    def call(self, function: Callable[P, R], *args: P.args, **kwargs: P.kwargs) -> R:
        """Run a Tidal call under the shared policy, retrying transient errors."""
        with self._state_lock:
            self._raise_if_circuit_open_locked(self._clock())
        for attempt in range(self.max_retries + 1):
            with self._semaphore:
                self._wait_for_turn()
                with self._state_lock:
                    self._requests += 1
                try:
                    result = function(*args, **kwargs)
                except TooManyRequests as error:
                    self._record_rate_limit(error, attempt)
                    if attempt >= self.max_retries:
                        self._open_circuit()
                        raise
                    with self._state_lock:
                        self._retries += 1
                    continue
                except requests.RequestException as error:
                    if not self._is_retryable_request_error(error):
                        raise
                    response = getattr(error, "response", None)
                    if response is not None and response.status_code == 429:
                        self._record_rate_limit(error, attempt)
                    else:
                        self._record_transient_error(error, attempt)
                    if attempt >= self.max_retries:
                        if response is not None and response.status_code == 429:
                            self._open_circuit()
                        raise
                    with self._state_lock:
                        self._retries += 1
                    continue
            self._record_success()
            return result
        raise AssertionError("unreachable")

    def snapshot(self) -> dict[str, Any]:
        """Return serializable telemetry for logs and SUMMARY output."""
        with self._state_lock:
            return {
                "max_concurrency": self.max_concurrency,
                "max_rate": round(self.max_rate, 2),
                "current_rate": round(self._current_rate, 2),
                "requests": self._requests,
                "rate_limited": self._rate_limited,
                "transient_errors": self._transient_errors,
                "circuit_rejections": self._circuit_rejections,
                "retries": self._retries,
            }
