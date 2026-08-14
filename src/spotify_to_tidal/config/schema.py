"""Typed configuration shape.

We use ``TypedDict`` (rather than dataclasses) because the YAML file is
loaded as plain dicts and we want the structural types to flow through
the rest of the code without forcing a copy step.
"""

from __future__ import annotations

from typing import List, Literal, Optional, TypedDict


class SpotifySettings(TypedDict, total=False):
    client_id: str
    client_secret: str
    username: str
    redirect_uri: str
    open_browser: bool


class PlaylistMapping(TypedDict):
    spotify_id: str
    tidal_id: str


class YtmusicSettings(TypedDict, total=False):
    headers_file: str
    user: Optional[str]
    client_id: Optional[str]
    client_secret: Optional[str]
    tidal_max_concurrency: int
    tidal_rate_limit: float


MatchingRoute = Literal[
    "tidal_to_spotify",
    "ytmusic_to_spotify",
    "tidal_to_ytmusic",
    "spotify_to_ytmusic",
    "spotify_to_tidal",
    "ytmusic_to_tidal",
]
MatchingMode = Literal["legacy", "shadow", "v2"]
MATCHING_ROUTES: tuple[MatchingRoute, ...] = (
    "tidal_to_spotify",
    "ytmusic_to_spotify",
    "tidal_to_ytmusic",
    "spotify_to_ytmusic",
    "spotify_to_tidal",
    "ytmusic_to_tidal",
)
MATCHING_MODES: tuple[MatchingMode, ...] = ("legacy", "shadow", "v2")


class MatchingSettings(TypedDict, total=False):
    routes: dict[MatchingRoute, MatchingMode]


class SyncSettings(TypedDict, total=False):
    spotify: SpotifySettings
    sync_playlists: List[PlaylistMapping]
    excluded_playlists: List[str]
    sync_favorites_default: bool
    max_concurrency: int
    rate_limit: int
    ytmusic: YtmusicSettings
    matching: MatchingSettings


class TidalSessionPayload(TypedDict):
    """Shape of a ``.session.yml`` file (Tidal OAuth tokens)."""

    session_id: str
    token_type: Literal["Bearer"]
    access_token: str
    refresh_token: str
