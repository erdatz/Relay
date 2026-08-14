"""Provider-agnostic typed contracts shared across layers.

These ``TypedDict``s replace the informal dicts that used to flow between
services, CLI commands and export writers. They are structural — a dict
is still a dict at runtime — so no behaviour changes, but every layer now
names the shape it produces and consumes, and the editor/type-checker can
catch a forgotten or misspelled key.

Rules:

* ``total=False`` — every key is optional, so partial records still
  type-check: a not-found track has no ``tidal_id``, a plain sync has no
  ``failed`` list.
* This package never imports third-party clients (``spotipy``,
  ``tidalapi``, ``ytmusicapi``), so ``domain/`` stays pure and the
  contracts remain usable from any layer.
"""

from __future__ import annotations

from typing import Any, TypeAlias, TypedDict

__all__ = [
    "SyncResult",
    "TrackRecord",
    "FailedTrackDetail",
    "PlaylistRef",
]


class SyncResult(TypedDict, total=False):
    """Aggregate stats returned by every sync / analyze / copy service.

    The core triplet (``total`` / ``matched`` / ``not_found``) is the
    SUMMARY contract (REQ-004) that every CLI command renders. The
    remaining keys are optional extras:

    * the Tidal→Tidal copy service fills ``cancelled``, ``skipped``,
      ``source_total`` and ``failed``;
    * the YT analyze path fills ``tidal_unavailable``,
      ``duration_seconds``, ``by_strategy``, ``telemetry_searched`` and
      ``tidal_governor``.
    """

    total: int
    matched: int
    not_found: int
    # Tidal→Tidal copy extras
    cancelled: bool
    skipped: int
    source_total: int
    failed: list[FailedTrackDetail]
    # YT analyze extras
    tidal_unavailable: int
    duration_seconds: float
    by_strategy: dict[str, int]
    telemetry_searched: int
    tidal_governor: dict[str, Any]


class FailedTrackDetail(TypedDict, total=False):
    """One track the destination refused, shown on the results screen."""

    id: int
    name: str | None
    artist: str | None


class TrackRecord(TypedDict, total=False):
    """One analyzed YT Music track (matched or not-found).

    Matched records carry ``tidal_id`` / ``tidal_title`` /
    ``tidal_artist`` / ``tidal_url`` / ``score``; not-found records carry
    ``reason`` instead. The ``source_*`` / ``target_*`` keys are legacy
    aliases the export writers also accept (reimport and Tidal→Tidal copy
    flows build records with those names).
    """

    yt_id: str
    yt_title: str
    yt_artists: list[str]
    yt_url: str
    yt_duration: int
    tidal_id: int
    tidal_title: str
    tidal_artist: str
    tidal_url: str
    score: float
    reason: str
    # Legacy aliases accepted by the export writers
    source_id: str
    source_artists: list[str]
    source_title: str
    source_url: str
    source_duration_ms: int
    target_id: int
    target_title: str
    target_artist: str
    target_url: str


# A Spotify playlist dict paired with its Tidal playlist (or None when the
# destination does not exist yet). Kept as a tuple alias — every service
# and CLI command unpacks it positionally.
PlaylistRef: TypeAlias = tuple[dict[str, Any], Any | None]
