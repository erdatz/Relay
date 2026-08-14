"""Non-authoritative comparison runner for staged matcher migrations."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from threading import Lock
from typing import Literal, Protocol

from ..domain.matching.v2 import (
    MatchDecision,
    MatchEvidence,
    MatchStatus,
    Provider,
    TrackIdentity,
)
from ..domain.matching.track_tokens import TrackTokens

LegacyMatchStatus = Literal["matched", "not_found"]
ShadowStatus = MatchStatus | Literal["error"]


class _MatchingEngine(Protocol):
    async def find_match(
        self, source_track: TrackIdentity, target_provider: Provider
    ) -> MatchDecision: ...


@dataclass(frozen=True)
class ShadowComparison:
    """One legacy outcome compared with one v2 decision."""

    source_provider: Provider
    source_id: str
    target_provider: Provider
    legacy_status: LegacyMatchStatus
    legacy_target_id: str | None
    v2_status: ShadowStatus
    v2_target_id: str | None
    disagreement: str
    decision: MatchDecision | None
    source_track: TrackIdentity
    error: str | None = None

    def as_dict(self) -> dict[str, object]:
        decision = self.decision
        evidence = decision.evidence if decision is not None else None
        return {
            "route": f"{self.source_provider}->{self.target_provider}",
            "source_id": self.source_id,
            "source": _track_as_dict(self.source_track),
            "legacy": {
                "status": self.legacy_status,
                "target_id": self.legacy_target_id,
            },
            "v2": {
                "status": self.v2_status,
                "target_id": self.v2_target_id,
                "strategy": decision.strategy if decision is not None else None,
                "matcher_version": (
                    decision.matcher_version if decision is not None else None
                ),
                "evidence": _evidence_as_dict(evidence),
                "top_candidates": (
                    [
                        {
                            "track": _track_as_dict(candidate.track),
                            "score": candidate.score,
                            "evidence": _evidence_as_dict(candidate.evidence),
                        }
                        for candidate in decision.alternatives[:3]
                    ]
                    if decision is not None
                    else []
                ),
            },
            "disagreement": self.disagreement,
            "error": self.error,
        }


def _track_as_dict(track: TrackIdentity) -> dict[str, object]:
    """Allow-listed metadata safe for durable shadow exports."""
    return {
        "provider": track.provider,
        "native_id": track.native_id,
        "title": track.title,
        "artists": list(track.artists),
        "featured_artists": list(track.featured_artists),
        "duration_ms": track.duration_ms,
        "isrc": track.isrc,
        "version": track.version,
        "album": track.album,
        "track_number": track.track_number,
        "year": track.year,
        "metadata_quality": track.metadata_quality,
    }


def _evidence_as_dict(evidence: MatchEvidence | None) -> dict[str, object] | None:
    if evidence is None:
        return None
    return {
        "title_score": evidence.title_score,
        "artist_score": evidence.artist_score,
        "duration_score": evidence.duration_score,
        "isrc_match": evidence.isrc_match,
        "version_compatible": evidence.version_compatible,
        "evidence_families": list(evidence.evidence_families),
        "contradictions": list(evidence.contradictions),
    }


@dataclass(frozen=True)
class ShadowComparisonSnapshot:
    comparisons: tuple[ShadowComparison, ...]
    by_route: dict[str, int]
    by_disagreement: dict[str, int]

    def to_ndjson(self) -> str:
        lines = [
            json.dumps(
                comparison.as_dict(),
                allow_nan=False,
                ensure_ascii=False,
                sort_keys=True,
            )
            for comparison in self.comparisons
        ]
        return "\n".join(lines) + ("\n" if lines else "")


class ShadowComparisonCollector:
    """Thread-safe, append-only collection of shadow comparisons."""

    def __init__(self) -> None:
        self._comparisons: list[ShadowComparison] = []
        self._lock = Lock()

    def record(self, comparison: ShadowComparison) -> None:
        with self._lock:
            self._comparisons.append(comparison)

    def snapshot(self) -> ShadowComparisonSnapshot:
        with self._lock:
            comparisons = tuple(self._comparisons)
            by_route: dict[str, int] = {}
            by_disagreement: dict[str, int] = {}
            for comparison in comparisons:
                route = (
                    f"{comparison.source_provider}->{comparison.target_provider}"
                )
                by_route[route] = by_route.get(route, 0) + 1
                category = comparison.disagreement
                by_disagreement[category] = by_disagreement.get(category, 0) + 1
            return ShadowComparisonSnapshot(
                comparisons,
                by_route,
                by_disagreement,
            )


class ShadowMatchRunner:
    """Run v2 only for observation; the supplied legacy ID stays authoritative."""

    def __init__(
        self, engine: _MatchingEngine, collector: ShadowComparisonCollector
    ) -> None:
        self._engine = engine
        self._collector = collector

    @property
    def collector(self) -> ShadowComparisonCollector:
        """The collector where every observation lands (snapshot it at will)."""
        return self._collector

    async def observe(
        self,
        *,
        source_track: TrackIdentity,
        target_provider: Provider,
        legacy_target_id: str | int | None,
    ) -> ShadowComparison | None:
        normalized_legacy_id = (
            str(legacy_target_id) if legacy_target_id is not None else None
        )
        try:
            decision = await self._engine.find_match(source_track, target_provider)
        except Exception as error:  # noqa: BLE001 — shadow is never authoritative
            comparison = ShadowComparison(
                source_provider=source_track.provider,
                source_id=source_track.native_id,
                target_provider=target_provider,
                legacy_status=(
                    "matched" if normalized_legacy_id is not None else "not_found"
                ),
                legacy_target_id=normalized_legacy_id,
                v2_status="error",
                v2_target_id=None,
                disagreement="shadow_error",
                decision=None,
                source_track=source_track,
                error=type(error).__name__,
            )
            self._collector.record(comparison)
            return comparison
        v2_target_id = (
            decision.selected.native_id if decision.selected is not None else None
        )
        comparison = ShadowComparison(
            source_provider=source_track.provider,
            source_id=source_track.native_id,
            target_provider=target_provider,
            legacy_status=(
                "matched" if normalized_legacy_id is not None else "not_found"
            ),
            legacy_target_id=normalized_legacy_id,
            v2_status=decision.status,
            v2_target_id=v2_target_id,
            disagreement=_classify_disagreement(normalized_legacy_id, decision),
            decision=decision,
            source_track=source_track,
        )
        self._collector.record(comparison)
        return comparison


def _classify_disagreement(
    legacy_target_id: str | None, decision: MatchDecision
) -> str:
    v2_target_id = decision.selected.native_id if decision.selected else None
    if legacy_target_id is not None:
        if legacy_target_id == v2_target_id:
            return "agreement"
        if v2_target_id is not None:
            return "candidate_disagreement"
        return f"legacy_match_v2_{decision.status}"
    if v2_target_id is not None:
        return "legacy_not_found_v2_match"
    if decision.status == "not_found":
        return "agreement"
    return f"legacy_not_found_v2_{decision.status}"


def track_identity_from_tokens(
    source_provider: Provider, tokens: TrackTokens
) -> TrackIdentity:
    """Build the v2 source model from the canonical legacy token view."""
    return TrackIdentity(
        provider=source_provider,
        native_id=tokens.source_id or "",
        title=tokens.title,
        artists=tokens.artists,
        duration_ms=tokens.duration_ms or None,
        isrc=tokens.isrc,
    )


def track_identity_from_source(
    source_provider: Provider, source_track: object, tokens: TrackTokens
) -> TrackIdentity:
    """Preserve provider metadata that the legacy token view does not carry."""
    identity = track_identity_from_tokens(source_provider, tokens)
    if source_provider == "tidal":
        album = getattr(source_track, "album", None)
        release_date = getattr(album, "release_date", None)
        return replace(
            identity,
            version=getattr(source_track, "version", None) or None,
            album=getattr(album, "name", None) or None,
            track_number=_positive_int(
                getattr(source_track, "track_num", None)
                or getattr(source_track, "track_number", None)
            ),
            year=_year(release_date),
            metadata_quality="high",
        )
    if source_provider == "ytmusic" and isinstance(source_track, dict):
        album = source_track.get("album")
        album_name = album.get("name") if isinstance(album, dict) else album
        return replace(
            identity,
            version=source_track.get("version") or None,
            album=str(album_name) if album_name else None,
            track_number=_positive_int(source_track.get("trackNumber")),
            year=_year(source_track.get("year")),
        )
    if source_provider == "spotify" and isinstance(source_track, dict):
        album = source_track.get("album") or {}
        return replace(
            identity,
            version=source_track.get("version") or None,
            album=album.get("name") or None,
            track_number=_positive_int(source_track.get("track_number")),
            year=_year(album.get("release_date")),
            metadata_quality="high",
        )
    return identity


def _positive_int(value: object) -> int | None:
    try:
        converted = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return converted if converted > 0 else None


def _year(value: object) -> int | None:
    if hasattr(value, "year"):
        return _positive_int(getattr(value, "year"))
    if isinstance(value, str) and len(value) >= 4:
        return _positive_int(value[:4])
    return _positive_int(value)


__all__ = [
    "ShadowComparison",
    "ShadowComparisonCollector",
    "ShadowComparisonSnapshot",
    "ShadowMatchRunner",
    "track_identity_from_source",
    "track_identity_from_tokens",
]
