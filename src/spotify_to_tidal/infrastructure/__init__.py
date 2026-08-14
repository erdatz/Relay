"""Cross-cutting infrastructure.

* :mod:`.cache` — persistent match-failure DB + in-memory match cache.
* :mod:`.rate_limiter` — leaky-bucket :class:`AsyncRateLimiter`.
* :mod:`.retry` — :func:`repeat_on_request_error` with exponential backoff.
* :mod:`.request_errors` — single home for retryable-error classification
  and ``Retry-After`` parsing (shared by ``retry``, the governor and Tidal auth).
"""

from .cache import MatchFailureDatabase, TrackMatchCache, get_default_caches
from .rate_limiter import AsyncRateLimiter, NullRateLimiter, RequestGovernor
from .adaptive_request_governor import AdaptiveRequestGovernor, AsyncGovernor
from .retry import repeat_on_request_error

__all__ = [
    "MatchFailureDatabase",
    "TrackMatchCache",
    "get_default_caches",
    "AsyncRateLimiter",
    "AdaptiveRequestGovernor",
    "AsyncGovernor",
    "NullRateLimiter",
    "RequestGovernor",
    "repeat_on_request_error",
]
