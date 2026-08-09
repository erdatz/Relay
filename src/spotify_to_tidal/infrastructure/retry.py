"""Retry decorator with exponential backoff for flaky upstream calls."""

from __future__ import annotations

import asyncio
import logging
import sys
import traceback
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


async def repeat_on_request_error(
    function: Callable[..., Awaitable[Any]],
    *args: Any,
    remaining: int = 5,
    **kwargs: Any,
) -> Any:
    """Retry an awaitable up to 5 times on transient network errors.

    Recognises ``TooManyRequests``, ``RequestException`` and
    ``SpotifyException``. Sleep grows from 1s → 10s → 60s → 5min → 10min.
    Aborts the process (``sys.exit(1)``) if all retries are exhausted —
    same semantics as the legacy implementation.
    """
    try:
        return await function(*args, **kwargs)
    except (
        tidalapi.exceptions.TooManyRequests,
        requests.exceptions.RequestException,
        spotipy.exceptions.SpotifyException,
    ) as e:
        if remaining:
            log.warning("%s occurred, retrying %d times", e, remaining)
        else:
            log.error("%s could not be recovered", e)

        if (
            isinstance(e, requests.exceptions.RequestException)
            and e.response is not None
        ):
            log.warning("Response message: %s", e.response.text)
            log.warning("Response headers: %s", e.response.headers)

        if not remaining:
            log.error("Aborting sync; args were: %s", args)
            log.error(traceback.format_exc())
            sys.exit(1)

        await asyncio.sleep(_SLEEP_SCHEDULE.get(remaining, 1))
        return await repeat_on_request_error(
            function, *args, remaining=remaining - 1, **kwargs
        )
