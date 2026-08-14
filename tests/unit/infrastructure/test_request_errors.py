"""Tests for :mod:`spotify_to_tidal.infrastructure.request_errors`.

The retryable/Retry-After logic used to live in three places (``retry.py``,
the adaptive governor and the Tidal auth restore path). These tests pin the
single consolidated contract so the callers can only drift from each other
by changing this module.
"""

from __future__ import annotations

from email.utils import formatdate

import requests
import spotipy
import tidalapi

from spotify_to_tidal.infrastructure.request_errors import (
    RETRYABLE_STATUS,
    is_retryable_request_error,
    retry_after_seconds,
)


def test_retryable_status_set_is_the_documented_five() -> None:
    assert RETRYABLE_STATUS == frozenset({429, 500, 502, 503, 504})


# --- is_retryable_request_error -------------------------------------------


def test_tidal_too_many_requests_is_retryable() -> None:
    assert is_retryable_request_error(tidalapi.exceptions.TooManyRequests("429"))


def test_spotify_retryable_http_statuses_are_retryable() -> None:
    for status in (429, 500, 502, 503, 504):
        exc = spotipy.exceptions.SpotifyException(status, "x", "msg")
        assert is_retryable_request_error(exc)


def test_spotify_permanent_http_statuses_are_not_retryable() -> None:
    for status in (401, 403, 404):
        exc = spotipy.exceptions.SpotifyException(status, "x", "msg")
        assert not is_retryable_request_error(exc)


def test_requests_retryable_http_statuses_are_retryable() -> None:
    for status in (429, 500, 502, 503, 504):
        response = requests.Response()
        response.status_code = status
        exc = requests.HTTPError("boom", response=response)
        assert is_retryable_request_error(exc)


def test_requests_permanent_http_error_is_not_retryable() -> None:
    response = requests.Response()
    response.status_code = 400
    exc = requests.HTTPError("bad", response=response)
    assert not is_retryable_request_error(exc)


def test_requests_connection_error_without_response_is_retryable() -> None:
    assert is_retryable_request_error(requests.ConnectionError("net down"))


def test_unrelated_exception_is_not_retryable() -> None:
    assert not is_retryable_request_error(ValueError("nope"))


# --- retry_after_seconds ----------------------------------------------------


def test_retry_after_attribute_is_honored() -> None:
    exc = tidalapi.exceptions.TooManyRequests("429", retry_after=7)
    assert retry_after_seconds(exc) == 7.0


def test_retry_after_numeric_header_is_honored() -> None:
    response = requests.Response()
    response.headers["Retry-After"] = "7"
    exc = requests.HTTPError("429", response=response)
    assert retry_after_seconds(exc) == 7.0


def test_retry_after_http_date_is_honored_with_wall_clock() -> None:
    response = requests.Response()
    response.headers["Retry-After"] = formatdate(1_060, usegmt=True)
    exc = requests.HTTPError("429", response=response)
    assert retry_after_seconds(exc, wall_clock=lambda: 1_000) == 60.0


def test_missing_retry_after_returns_none() -> None:
    assert retry_after_seconds(requests.ConnectionError("net down")) is None


def test_garbage_retry_after_returns_none() -> None:
    response = requests.Response()
    response.headers["Retry-After"] = "not-a-date"
    exc = requests.HTTPError("429", response=response)
    assert retry_after_seconds(exc) is None
