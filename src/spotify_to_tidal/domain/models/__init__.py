"""Provider-agnostic domain entities."""

from .match_result import MatchResult, MatchStats, NotFoundResult
from .playlist import PlaylistRef
from .spotify_types import (
    SpotifyAlbum,
    SpotifyArtist,
    SpotifyFollower,
    SpotifyImage,
    SpotifyTrack,
)
from .track import Track

__all__ = [
    "MatchResult",
    "MatchStats",
    "NotFoundResult",
    "PlaylistRef",
    "SpotifyAlbum",
    "SpotifyArtist",
    "SpotifyFollower",
    "SpotifyImage",
    "SpotifyTrack",
    "Track",
]
