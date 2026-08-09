"""Lightweight, provider-agnostic playlist reference."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PlaylistRef:
    """A reference to an external playlist.

    The :class:`PlaylistRef` is the minimal information needed to
    *identify* a playlist across providers — it deliberately does NOT
    carry tracks. Use the corresponding provider client to materialise
    the tracks.
    """

    id: str
    name: str
    track_count: int = 0
    description: str = ""
    is_liked_songs: bool = False
