"""Cross-cutting infrastructure.

* :mod:`.cache` — persistent match-failure DB + in-memory match cache.
* :mod:`.rate_limiter` — leaky-bucket :class:`AsyncRateLimiter`.
* :mod:`.retry` — :func:`repeat_on_request_error` with exponential backoff.
"""

from .cache import MatchFailureDatabase, TrackMatchCache, get_default_caches
from .rate_limiter import AsyncRateLimiter, NullRateLimiter
from .adaptive_request_governor import AdaptiveRequestGovernor
from .retry import repeat_on_request_error

__all__ = [
    "MatchFailureDatabase",
    "TrackMatchCache",
    "get_default_caches",
    "AsyncRateLimiter",
    "AdaptiveRequestGovernor",
    "NullRateLimiter",
    "repeat_on_request_error",
]
