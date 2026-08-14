"""Retry decorator with exponential backoff for flaky upstream calls."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

import requests
import spotipy
import tidalapi

from .request_errors import is_retryable_request_error, retry_after_seconds

__all__ = ["repeat_on_request_error"]

log = logging.getLogger(__name__)


_SLEEP_SCHEDULE = {
    5: 1,
    4: 10,
    3: 60,
    2: 5 * 60,
    1: 10 * 60,
}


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
        if not is_retryable_request_error(e):
            raise
        if not remaining:
            log.error("Retries exhausted for %s: %s", type(e).__name__, e)
            raise
        delay = retry_after_seconds(e) or _SLEEP_SCHEDULE.get(remaining, 1)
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
