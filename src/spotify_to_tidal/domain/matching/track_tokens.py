"""Provider-agnostic track tokenisation.

Every new sync route (Spotify → Spotify, Tidal/Spotify → YouTube Music,
Tidal/YouTube Music → Spotify) needs to compare tracks across services
that expose different object models:

* Tidal objects (``tidalapi``): ``name`` / ``artists`` (list of
  ``Artist.name``) / ``duration`` (seconds) / ``isrc``.
* Spotify tracks: plain dicts with ``name`` / ``artists[].name`` /
  ``duration_ms`` / ``external_ids.isrc``.
* YT Music tracks (``ytmusicapi`` or the YouTube Data adapter): dicts
  with ``title`` / ``artists[].name`` / ``duration_seconds`` (or a
  ``duration`` "M:SS" string) / ``videoId``.

:func:`from_tidal`, :func:`from_spotify` and :func:`from_ytmusic`
collapse those shapes onto one frozen :class:`TrackTokens` ficha, which
is the single input of :mod:`..matching.generic`. Pure module — no
third-party imports, no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = ["TrackTokens", "from_tidal", "from_spotify", "from_ytmusic"]


@dataclass(frozen=True, slots=True)
class TrackTokens:
    """Normalised view of a track, whatever service it came from."""

    title: str
    artists: tuple[str, ...]
    duration_ms: int
    isrc: str | None = None
    # Service-native id (Spotify track id, YT video id, Tidal track id) —
    # used for dedup / progress bookkeeping, never for matching.
    source_id: str | None = None


# ---------------------------------------------------------------------------
# Tidal (duck-typed objects: .name / .artists[].name / .duration / .isrc)
# ---------------------------------------------------------------------------
def from_tidal(track: Any) -> TrackTokens:
    """Tokenise a ``tidalapi`` track (or any duck-typed equivalent)."""
    title = str(getattr(track, "name", "") or "")
    artists: list[str] = []
    raw_artists = getattr(track, "artists", None) or []
    for artist in raw_artists:
        name = getattr(artist, "name", "") or ""
        if name:
            artists.append(str(name))
    duration = getattr(track, "duration", None) or 0
    isrc = getattr(track, "isrc", None) or None
    track_id = getattr(track, "id", None)
    return TrackTokens(
        title=title,
        artists=tuple(artists),
        duration_ms=int(float(duration) * 1000),
        isrc=str(isrc) if isrc else None,
        source_id=str(track_id) if track_id is not None else None,
    )


# ---------------------------------------------------------------------------
# Spotify (plain dicts)
# ---------------------------------------------------------------------------
def from_spotify(track: dict) -> TrackTokens:
    """Tokenise a Spotify track dict (``playlist_tracks`` / ``search`` item)."""
    title = str(track.get("name") or "")
    artists = tuple(
        str(a.get("name"))
        for a in (track.get("artists") or [])
        if a and a.get("name")
    )
    isrc = ((track.get("external_ids") or {}).get("isrc")) or None
    return TrackTokens(
        title=title,
        artists=artists,
        duration_ms=int(track.get("duration_ms") or 0),
        isrc=str(isrc) if isrc else None,
        source_id=track.get("id") or None,
    )


# ---------------------------------------------------------------------------
# YT Music (ytmusicapi / YouTube Data adapter dicts)
# ---------------------------------------------------------------------------
_COLON_DURATION_RE = re.compile(
    r"^(?:(\d+):)?(\d+):(\d{1,2})$"
)


def _duration_to_ms(track: dict) -> int:
    seconds = track.get("duration_seconds")
    if seconds:
        return int(float(seconds) * 1000)
    raw = track.get("duration")
    if isinstance(raw, str) and raw.strip():
        match = _COLON_DURATION_RE.match(raw.strip())
        if match:
            hours, minutes, secs = match.groups()
            total = int(minutes) * 60 + int(secs)
            if hours:
                total += int(hours) * 3600
            return total * 1000
    if raw:
        # int/float: assume milliseconds (Spotify-style), matching the
        # ytmusicapi duration_seconds convention for the str form above.
        return int(float(raw) * 1000)
    return 0


def from_ytmusic(track: dict) -> TrackTokens:
    """Tokenise a YT Music track dict.

    Accepts the ``ytmusicapi`` shape (``videoId`` / ``title`` /
    ``artists[].name`` / ``duration_seconds``) and the YouTube Data
    adapter shape produced by ``youtube_data._track_from_video`` (same
    keys, plus ``duration_seconds``). A ``duration`` "M:SS" string is
    also accepted for search results from older ytmusicapi versions.
    """
    title = str(track.get("title") or track.get("name") or "")
    if not title.strip():
        raise ValueError("YT Music track without a title")
    artists = tuple(
        str(a.get("name"))
        for a in (track.get("artists") or [])
        if a and a.get("name")
    )
    return TrackTokens(
        title=title,
        artists=artists,
        duration_ms=_duration_to_ms(track),
        isrc=None,
        source_id=track.get("videoId") or track.get("video_id") or None,
    )
