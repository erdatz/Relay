"""Safe JSON projections for provider-neutral matching decisions."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass

from ..matching.v2 import (
    MatchDecision,
    MatchEvidence,
    Provider,
    RankedCandidate,
    TrackIdentity,
)


@dataclass(frozen=True)
class MatchDecisionRecord:
    """All domain context needed to export one provider-neutral decision."""

    source_track: TrackIdentity
    target_provider: Provider
    decision: MatchDecision


def _track_metadata(track: TrackIdentity) -> dict[str, object]:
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


def _evidence(evidence: MatchEvidence | None) -> dict[str, object] | None:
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


def _candidate(candidate: RankedCandidate) -> dict[str, object]:
    return {
        "track": _track_metadata(candidate.track),
        "score": candidate.score,
        "evidence": _evidence(candidate.evidence),
    }


def serialize_match_decision(
    *,
    source_track: TrackIdentity,
    target_provider: Provider,
    decision: MatchDecision,
) -> dict[str, object]:
    """Project a decision into JSON-native, explicitly allow-listed metadata."""
    top_candidates = decision.alternatives[:3]
    return {
        "source": _track_metadata(source_track),
        "target_provider": target_provider,
        "status": decision.status,
        "selected": (
            _track_metadata(decision.selected) if decision.selected is not None else None
        ),
        "top_candidates": [_candidate(candidate) for candidate in top_candidates],
        "top1_score": decision.top1_score,
        "margin": decision.margin,
        "evidence": _evidence(decision.evidence),
        "contradictions": (
            list(decision.evidence.contradictions)
            if decision.evidence is not None
            else []
        ),
        "strategy": decision.strategy,
        "matcher_version": decision.matcher_version,
    }


def match_decision_to_json(
    *,
    source_track: TrackIdentity,
    target_provider: Provider,
    decision: MatchDecision,
) -> str:
    """Serialize one decision as strict, UTF-8-friendly JSON text."""
    return json.dumps(
        serialize_match_decision(
            source_track=source_track,
            target_provider=target_provider,
            decision=decision,
        ),
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
    )


def match_decisions_to_ndjson(
    records: Iterable[MatchDecisionRecord], *, ambiguous_only: bool = False
) -> str:
    """Serialize decisions as newline-delimited JSON, optionally only ambiguous."""
    lines = [
        match_decision_to_json(
            source_track=record.source_track,
            target_provider=record.target_provider,
            decision=record.decision,
        )
        for record in records
        if not ambiguous_only or record.decision.status == "ambiguous"
    ]
    return "\n".join(lines) + ("\n" if lines else "")


__all__ = [
    "MatchDecisionRecord",
    "match_decision_to_json",
    "match_decisions_to_ndjson",
    "serialize_match_decision",
]
