"""Single home for classifying transient HTTP errors and reading Retry-After.

The sync services, the async retry wrapper and the adaptive governor all
need the same two answers about an upstream error: "is this transient
(worth retrying)?" and "how long does the server want us to wait?". These
used to live in three places (``retry.py``, the governor and the Tidal
auth restore path) and drifted; this module is the one source of truth.

Layer note: this module imports the vendor SDKs (``requests``, ``spotipy``,
``tidalapi``) only to classify their exception types — it never calls them.
"""

from __future__ import annotations

from collections.abc import Callable
from email.utils import parsedate_to_datetime
import time
from typing import Any

import requests
import spotipy
import tidalapi

__all__ = ["RETRYABLE_STATUS", "is_retryable_request_error", "retry_after_seconds"]

# HTTP statuses worth retrying. Everything else (401/403 auth failures,
# 404s, other 4xx) is permanent and raised immediately.
RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def is_retryable_request_error(error: Exception) -> bool:
    """Classify an exception as transient (retry) vs permanent (raise).

    * Tidal ``TooManyRequests`` — always transient.
    * Spotify API errors — transient when the HTTP status is retryable.
    * ``requests`` errors — transient when there is no response (connect
      timeouts) or the status is retryable.
    * Anything else — permanent.
    """
    if isinstance(error, tidalapi.exceptions.TooManyRequests):
        return True
    if isinstance(error, spotipy.exceptions.SpotifyException):
        return error.http_status in RETRYABLE_STATUS
    if isinstance(error, requests.exceptions.RequestException):
        response = error.response
        if response is None:
            return True
        return response.status_code in RETRYABLE_STATUS
    return False


def retry_after_seconds(
    error: Exception,
    *,
    wall_clock: Callable[[], float] = time.time,
) -> float | None:
    """Read how long the server wants us to wait, when it says so.

    Checks ``error.retry_after`` (Tidal's ``TooManyRequests`` carries it)
    first, then a ``Retry-After`` header (seconds or HTTP-date). Returns
    ``None`` when the error carries no usable hint. ``wall_clock`` is
    injectable so tests can pin "now" for HTTP-date headers.
    """
    value: Any = getattr(error, "retry_after", None)
    if value is None:
        response = getattr(error, "response", None)
        headers = getattr(response, "headers", None)
        value = headers.get("Retry-After") if headers else None
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        pass
    try:
        retry_at = parsedate_to_datetime(str(value)).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None
    return max(0.0, retry_at - wall_clock())
