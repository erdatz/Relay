"""YouTube Music authentication.

Two modes are supported:

1. **Browser headers** — replays a logged-in browser session via
   ``ytmusicapi``. Comes with helpers to clean Chromium DevTools garbage
   keys and refresh the time-based ``SAPISIDHASH`` ``authorization``
   header.
2. **OAuth** — uses ``ytmusicapi.OAuthCredentials`` with a Google
   Cloud Client ID / Secret. More robust for long sessions.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from http.cookies import SimpleCookie
from pathlib import Path

try:
    from ytmusicapi import YTMusic
except ImportError:  # pragma: no cover
    YTMusic = None  # type: ignore[assignment]

from spotify_to_tidal.infrastructure.session_paths import chmod_private

from .youtube_data import YouTubeDataSession

__all__ = [
    "open_ytmusic_session",
    "clean_ytmusic_headers_file",
    "refresh_ytmusic_browser_auth",
]


# ---------------------------------------------------------------------------
# Header sanitisation
# ---------------------------------------------------------------------------
_PSEUDO_KEY_REQUESTS = ("/youtubei/", "/youtube.com/")
_PSEUDO_KEY_VALUES = {"https", "http", "POST", "GET", "PUT", "DELETE"}


def _extract_sapisid_from_cookie(cookie_header: str) -> str | None:
    """Pull the SAPISID cookie value used to compute the SAPISIDHASH token."""
    if not cookie_header:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(cookie_header.replace('"', ""))
    except Exception:  # noqa: BLE001
        return None
    for key in ("__Secure-3PAPISID", "SAPISID"):
        if key in cookie:
            return cookie[key].value
    return None


def clean_ytmusic_headers_file(
    headers_file: str, *, save_back: bool = True
) -> dict | None:
    """Remove bogus pseudo-header keys from a saved YT Music headers JSON.

    When users copy "Headers (separate lines)" from Chromium DevTools,
    ``ytmusicapi``'s parser mis-maps the request line value
    (e.g. ``"/youtubei/v1/browse?prettyPrint=false"``) onto a literal
    key. YouTube Music then rejects every request with an empty body.

    See https://github.com/sigma67/ytmusicapi/issues (observed Jun 2026).
    """
    path = Path(headers_file)
    if not path.exists():
        return None
    try:
        with path.open("r", encoding="utf-8") as f:
            headers = json.load(f)
    except Exception:  # noqa: BLE001
        return None

    cleaned: dict = {}
    garbage: list[tuple] = []
    for k, v in headers.items():
        if not isinstance(k, str) or not isinstance(v, str):
            cleaned[k] = v
            continue
        if any(token in k for token in _PSEUDO_KEY_REQUESTS):
            garbage.append((k, v))
            continue
        if k.lower() in {"music.youtube.com", "www.youtube.com", "youtube.com"}:
            garbage.append((k, v))
            continue
        if v in _PSEUDO_KEY_VALUES and k.lower() not in {
            "method",
            "scheme",
            ":method",
            ":scheme",
        }:
            if " " in k or "/" in k or k.lower() not in {
                "accept",
                "authorization",
                "cookie",
                "origin",
                "referer",
                "user-agent",
            }:
                garbage.append((k, v))
                continue
        cleaned[k] = v

    if garbage and save_back:
        with path.open("w", encoding="utf-8") as f:
            json.dump(cleaned, f, ensure_ascii=True, indent=4, sort_keys=True)
        chmod_private(str(path))
    return cleaned


def refresh_ytmusic_browser_auth(headers_file: str) -> None:
    """Refresh the SAPISIDHASH ``authorization`` header in-place.

    Long sync sessions otherwise start failing with empty responses
    once the ~1h browser auth token expires. Pattern adapted from
    ``marloendothermal406/spotify-ytmusic-tools`` (June 2026).
    """
    path = Path(headers_file)
    with path.open("r", encoding="utf-8") as f:
        headers = json.load(f)
    cookie_header = headers.get("cookie", "")
    sapisid = _extract_sapisid_from_cookie(cookie_header)
    if not sapisid:
        return
    origin = "https://music.youtube.com"
    unix_ts = str(int(time.time()))
    sha = hashlib.sha1()
    sha.update(f"{unix_ts} {sapisid} {origin}".encode("utf-8"))
    headers["authorization"] = f"SAPISIDHASH {unix_ts}_{sha.hexdigest()}"
    headers["origin"] = origin
    with path.open("w", encoding="utf-8") as f:
        json.dump(headers, f, ensure_ascii=True, indent=4, sort_keys=True)
    chmod_private(str(path))


# ---------------------------------------------------------------------------
# Session factory
# ---------------------------------------------------------------------------
def open_ytmusic_session(
    headers_file: str = ".ytmusic_headers.json",
    user: str | None = None,
    client_id: str | None = None,
    client_secret: str | None = None,
):
    """Authenticate against YouTube Music.

    If the file name contains ``oauth.json`` we use the OAuth flow,
    otherwise we treat it as a browser-headers JSON.  The Electron app passes
    an official short-lived YouTube Data API token through the child-process
    environment; that mode intentionally requires no credential file.
    """
    official_token = os.environ.get("RELAY_YOUTUBE_ACCESS_TOKEN", "").strip()
    if official_token:
        return YouTubeDataSession(official_token)

    if YTMusic is None:
        raise ImportError(
            "ytmusicapi is not installed. Run `pip install ytmusicapi` to "
            "add YouTube Music support."
        )
    path = Path(headers_file)
    if not path.exists():
        raise FileNotFoundError(
            f"YouTube Music headers file not found: {headers_file}\n"
            "Run `spotify_to_tidal --ytmusic-setup` to create it interactively, "
            "or see the README for manual instructions."
        )

    is_oauth = "oauth.json" in path.name
    if not is_oauth:
        # Auto-cleanup: strip pseudo-header garbage so YouTube Music doesn't
        # reject every request with an empty body.
        clean_ytmusic_headers_file(headers_file)

    try:
        if is_oauth:
            if not client_id or not client_secret:
                raise ValueError(
                    "To use OAuth, you must provide both client_id and "
                    "client_secret in your config.yml."
                )
            from ytmusicapi import OAuthCredentials

            creds = OAuthCredentials(client_id, client_secret)
            return YTMusic(headers_file, user=user, oauth_credentials=creds)
        return YTMusic(headers_file, user=user)
    except Exception as e:
        raise RuntimeError(f"Error opening YouTube Music session: {e}") from e
