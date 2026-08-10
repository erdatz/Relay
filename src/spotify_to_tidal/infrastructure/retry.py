"""Retry decorator with exponential backoff for flaky upstream calls."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import requests
import spotipy
import tidalapi

__all__ = ["repeat_on_request_error"]

log = logging.getLogger(__name__)


_SLEEP_SCHEDULE = {
    5: 1,
    4: 10,
    3: 60,
    2: 5 * 60,
    1: 10 * 60,
}

# HTTP statuses worth retrying. Everything else (401/403 auth failures,
# 404s, other 4xx) is permanent and raised immediately.
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


def _retry_after_seconds(e: Exception) -> float | None:
    """Read a ``Retry-After`` header (seconds or HTTP-date) when present."""
    response = getattr(e, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    value = headers.get("Retry-After")
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _is_retryable(e: Exception) -> bool:
    """Classify an exception as transient (retry) vs permanent (raise)."""
    if isinstance(e, tidalapi.exceptions.TooManyRequests):
        return True
    if isinstance(e, spotipy.exceptions.SpotifyException):
        return e.http_status in _RETRYABLE_STATUS
    if isinstance(e, requests.exceptions.RequestException):
        if e.response is not None:
            return e.response.status_code in _RETRYABLE_STATUS
        # Connection errors / timeouts without a response are transient.
        return True
    return False


async def repeat_on_request_error(
    function: Callable[..., Awaitable[Any]],
    *args: Any,
    remaining: int = 5,
    **kwargs: Any,
) -> Any:
    """Retry an awaitable up to 5 times on transient network errors.

    Retryable: Tidal ``TooManyRequests``, HTTP 429/5xx, connection
    errors. Non-retryable (Spotify 401/403/404 and other 4xx) raise
    immediately so auth failures surface fast instead of burning 16
    minutes of backoff. ``Retry-After`` is honored when present. On
    exhaustion the last exception is re-raised — this function never
    calls ``sys.exit``, so a batch caller can fail one track without
    killing the process.
    """
    try:
        return await function(*args, **kwargs)
    except (
        tidalapi.exceptions.TooManyRequests,
        requests.exceptions.RequestException,
        spotipy.exceptions.SpotifyException,
    ) as e:
        if not _is_retryable(e):
            raise
        if not remaining:
            log.error("Retries exhausted for %s: %s", type(e).__name__, e)
            raise
        delay = _retry_after_seconds(e) or _SLEEP_SCHEDULE.get(remaining, 1)
        # Clamp: Retry-After=0 (burst de reintentos) o valores enormes
        # (horas) no deben ni martillar ni congelar la sync.
        delay = min(max(delay, 1.0), 120.0)
        log.warning(
            "%s occurred, retrying in %.0fs (%d retries left)",
            e,
            delay,
            remaining,
        )
        await asyncio.sleep(delay)
        return await repeat_on_request_error(
            function, *args, remaining=remaining - 1, **kwargs
        )
