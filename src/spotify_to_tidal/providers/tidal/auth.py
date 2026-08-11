"""Tidal OAuth helper."""

from __future__ import annotations

import logging
import webbrowser
from typing import TYPE_CHECKING

import requests
import tidalapi
import yaml
from tidalapi.exceptions import TooManyRequests

from spotify_to_tidal.infrastructure.session_paths import chmod_private, resolve_session_path

if TYPE_CHECKING:
    from spotify_to_tidal.infrastructure.adaptive_request_governor import (
        AdaptiveRequestGovernor,
    )

__all__ = ["open_tidal_session"]

log = logging.getLogger(__name__)


def open_tidal_session(
    config: dict | None = None,
    session_file: str | None = None,
    request_governor: "AdaptiveRequestGovernor | None" = None,
) -> tidalapi.Session:
    """Open or restore a Tidal OAuth session.

    1. If ``session_file`` exists, try to restore the saved tokens.
    2. Otherwise launch the OAuth flow and persist the new tokens to
       ``session_file``.
    """
    session_file = resolve_session_path(session_file or ".session.yml")
    try:
        with open(session_file, "r", encoding="utf-8") as fh:
            previous = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError):
        previous = None

    session = tidalapi.Session(config=config) if config else tidalapi.Session()

    def tidal_call(function, *args, **kwargs):
        if request_governor is not None:
            return request_governor.call(function, *args, **kwargs)
        return function(*args, **kwargs)

    if previous:
        try:
            if tidal_call(
                session.load_oauth_session,
                token_type=previous["token_type"],
                access_token=previous["access_token"],
                refresh_token=previous["refresh_token"],
            ):
                return session
        except Exception as e:  # noqa: BLE001
            if request_governor is not None:
                if isinstance(e, TooManyRequests):
                    raise
                if isinstance(e, requests.RequestException):
                    response = getattr(e, "response", None)
                    if response is None or response.status_code in {
                        429, 500, 502, 503, 504
                    }:
                        raise
            log.warning("Error loading previous Tidal Session: %s", e)

    login, future = tidal_call(session.login_oauth)
    log.info("Login with the webbrowser: %s", login.verification_uri_complete)
    url = login.verification_uri_complete
    if not url.startswith("https://"):
        url = "https://" + url
    webbrowser.open(url)
    tidal_call(future.result)

    with open(session_file, "w", encoding="utf-8") as fh:
        yaml.dump(
            {
                "session_id": session.session_id,
                "token_type": session.token_type,
                "access_token": session.access_token,
                "refresh_token": session.refresh_token,
            },
            fh,
        )
    chmod_private(session_file)
    return session
