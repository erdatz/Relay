"""Tests for :mod:`spotify_to_tidal.infrastructure.retry`."""

import asyncio

import pytest
import requests
import spotipy
import tidalapi

from spotify_to_tidal.infrastructure.retry import repeat_on_request_error


def test_non_retryable_auth_error_raises_immediately(mocker):
    """Spotify 401 must not burn the retry schedule."""

    async def _boom():
        raise spotipy.exceptions.SpotifyException(401, "unauthorized", "msg")

    with pytest.raises(spotipy.exceptions.SpotifyException):
        asyncio.run(repeat_on_request_error(_boom))


def test_retryable_then_success(mocker):
    calls = {"n": 0}
    mocker.patch("asyncio.sleep", new=mocker.AsyncMock())

    async def _flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise tidalapi.exceptions.TooManyRequests("rate limited")
        return "ok"

    result = asyncio.run(repeat_on_request_error(_flaky, remaining=5))
    assert result == "ok"
    assert calls["n"] == 3


def test_exhaustion_reraises_without_sys_exit(mocker):
    """Exhausted retries re-raise — the legacy code called sys.exit(1)."""
    sys_exit = mocker.patch("sys.exit")
    mocker.patch("asyncio.sleep", new=mocker.AsyncMock())

    async def _always_fails():
        raise requests.exceptions.ConnectionError("net down")

    with pytest.raises(requests.exceptions.ConnectionError):
        asyncio.run(repeat_on_request_error(_always_fails, remaining=2))
    sys_exit.assert_not_called()


def test_retry_after_header_is_honored(mocker):
    calls = {"n": 0}
    sleep = mocker.patch("asyncio.sleep", new=mocker.AsyncMock())

    async def _flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            exc = requests.exceptions.HTTPError("429")
            exc.response = requests.Response()
            exc.response.status_code = 429
            exc.response.headers = {"Retry-After": "7"}
            raise exc
        return "ok"

    result = asyncio.run(repeat_on_request_error(_flaky, remaining=5))
    assert result == "ok"
    assert sleep.await_args_list[0].args[0] == 7.0


def test_retry_after_zero_is_clamped(mocker):
    """Retry-After=0 must not turn into an instant re-request burst."""
    calls = {"n": 0}
    sleep = mocker.patch("asyncio.sleep", new=mocker.AsyncMock())

    async def _flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            exc = requests.exceptions.HTTPError("429")
            exc.response = requests.Response()
            exc.response.status_code = 429
            exc.response.headers = {"Retry-After": "0"}
            raise exc
        return "ok"

    result = asyncio.run(repeat_on_request_error(_flaky, remaining=5))
    assert result == "ok"
    assert sleep.await_args_list[0].args[0] == 1.0


def test_retry_after_huge_is_clamped(mocker):
    """Retry-After of hours must not freeze the sync."""
    sleep = mocker.patch("asyncio.sleep", new=mocker.AsyncMock())

    async def _flaky():
        exc = requests.exceptions.HTTPError("429")
        exc.response = requests.Response()
        exc.response.status_code = 429
        exc.response.headers = {"Retry-After": "99999"}
        raise exc

    with pytest.raises(requests.exceptions.HTTPError):
        asyncio.run(repeat_on_request_error(_flaky, remaining=2))
    assert sleep.await_args_list[0].args[0] == 120.0
