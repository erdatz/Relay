"""Match results returned by the scoring algorithms.

These are deliberately plain dataclasses so they can be serialised to
CSV / JSON / TXT without adapters.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class MatchResult:
    """A successful match between a source track and a destination track."""

    source_id: str
    source_title: str
    source_artists: list[str]
    source_url: str
    source_duration_ms: int

    target_id: str | int
    target_title: str
    target_artist: str
    target_url: str

    score: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_ytmusic_dict(cls, d: dict) -> "MatchResult":
        """Build from the dict shape produced by ``ytmusic_sync_service``."""
        return cls(
            source_id=d["yt_id"],
            source_title=d["yt_title"],
            source_artists=list(d.get("yt_artists") or []),
            source_url=d.get("yt_url", ""),
            source_duration_ms=int(d.get("yt_duration") or 0),
            target_id=d["tidal_id"],
            target_title=d.get("tidal_title", ""),
            target_artist=d.get("tidal_artist", ""),
            target_url=d.get("tidal_url", ""),
            score=float(d.get("score", 0.0)),
        )


@dataclass(slots=True)
class NotFoundResult:
    """A source track that could not be matched."""

    source_id: str
    source_title: str
    source_artists: list[str]
    source_url: str
    source_duration_ms: int
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_ytmusic_dict(cls, d: dict) -> "NotFoundResult":
        """Build from the dict shape produced by ``ytmusic_sync_service``."""
        return cls(
            source_id=d["yt_id"],
            source_title=d["yt_title"],
            source_artists=list(d.get("yt_artists") or []),
            source_url=d.get("yt_url", ""),
            source_duration_ms=int(d.get("yt_duration") or 0),
            reason=d.get("reason", ""),
        )


@dataclass(slots=True)
class MatchStats:
    """Aggregated outcome of an analyze / sync pass."""

    total: int = 0
    matched: int = 0
    not_found: int = 0
    duration_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
