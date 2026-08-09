"""Provider-agnostic track representation.

The :class:`Track` dataclass is the lingua franca used by the matching
algorithms in :mod:`spotify_to_tidal.domain.matching` so that a single
scorer can compare tracks coming from different providers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class Track:
    """A minimal, provider-agnostic track.

    Attributes
    ----------
    id:
        The provider-specific identifier (Spotify id, Tidal id, YT videoId, …).
        Kept as a string for uniformity.
    name:
        Track title.
    artists:
        Ordered list of artist display names (primary first).
    album:
        Album title (empty string if unknown).
    duration_ms:
        Length in milliseconds.
    isrc:
        ISRC code if exposed by the provider (Spotify yes, YT Music no).
    version:
        Optional version suffix (e.g. ``Remastered 2009``) — Tidal exposes
        this separately from the title.
    raw:
        Original payload from the provider. Use ``raw`` for fields that are
        not promoted to the dataclass (e.g. images, track number).
    """

    id: str
    name: str
    artists: tuple[str, ...] = ()
    album: str = ""
    duration_ms: int = 0
    isrc: str | None = None
    version: str = ""
    raw: dict[str, Any] = field(default_factory=dict, hash=False, compare=False)

    @property
    def duration_seconds(self) -> float:
        return self.duration_ms / 1000.0
