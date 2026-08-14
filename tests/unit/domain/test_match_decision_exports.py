import json
from dataclasses import replace

from spotify_to_tidal.domain.exports import (
    MatchDecisionRecord,
    match_decision_to_json,
    match_decisions_to_ndjson,
    serialize_match_decision,
)
from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    MatchDecision,
    MatchEvidence,
    RankedCandidate,
    TrackIdentity,
)


def _evidence(*, contradictions: tuple[str, ...] = ()) -> MatchEvidence:
    return MatchEvidence(
        title_score=0.96,
        artist_score=0.93,
        duration_score=0.8,
        isrc_match=False,
        version_compatible=True,
        evidence_families=("title", "artist", "duration"),
        contradictions=contradictions,
    )


def _ambiguous_fixture() -> tuple[TrackIdentity, MatchDecision]:
    source = TrackIdentity(
        provider="spotify",
        native_id="source-1",
        title="Canción",
        artists=("Artista",),
        duration_ms=180_000,
        isrc="BO-ABC-12-12345",
        album="Álbum",
        year=2024,
        metadata_quality="high",
    )
    alternatives = tuple(
        RankedCandidate(
            CatalogTrack(
                provider="tidal",
                native_id=f"candidate-{index}",
                title=f"Canción {index}",
                artists=("Artista",),
                duration_ms=180_000 + index,
            ),
            score,
            _evidence(contradictions=("isrc",) if index == 1 else ()),
        )
        for index, score in enumerate((0.91, 0.89, 0.70, 0.50), start=1)
    )
    return source, MatchDecision(
        status="ambiguous",
        selected=None,
        alternatives=alternatives,
        evidence=alternatives[0].evidence,
        strategy="title_artist",
        matcher_version="phase2-v1",
        top1_score=0.91,
        margin=0.02,
    )


def test_serialize_ambiguous_decision_contains_explainable_top_three_only():
    source, decision = _ambiguous_fixture()

    exported = serialize_match_decision(
        source_track=source, target_provider="tidal", decision=decision
    )

    assert exported["status"] == "ambiguous"
    assert exported["strategy"] == "title_artist"
    assert exported["matcher_version"] == "phase2-v1"
    assert exported["source"] == {
        "provider": "spotify",
        "native_id": "source-1",
        "title": "Canción",
        "artists": ["Artista"],
        "featured_artists": [],
        "duration_ms": 180_000,
        "isrc": "BO-ABC-12-12345",
        "version": None,
        "album": "Álbum",
        "track_number": None,
        "year": 2024,
        "metadata_quality": "high",
    }
    assert exported["target_provider"] == "tidal"
    assert exported["selected"] is None
    assert exported["top1_score"] == 0.91
    assert exported["margin"] == 0.02
    assert [row["track"]["native_id"] for row in exported["top_candidates"]] == [
        "candidate-1",
        "candidate-2",
        "candidate-3",
    ]
    assert exported["top_candidates"][0]["evidence"] == {
        "title_score": 0.96,
        "artist_score": 0.93,
        "duration_score": 0.8,
        "isrc_match": False,
        "version_compatible": True,
        "evidence_families": ["title", "artist", "duration"],
        "contradictions": ["isrc"],
    }
    assert exported["evidence"]["contradictions"] == ["isrc"]
    assert exported["contradictions"] == ["isrc"]
    json.dumps(exported, allow_nan=False)


def test_json_and_ndjson_are_observable_and_can_filter_to_ambiguous_decisions():
    source, ambiguous = _ambiguous_fixture()
    matched = MatchDecision(
        status="matched",
        selected=ambiguous.alternatives[0].track,
        alternatives=ambiguous.alternatives[:1],
        evidence=ambiguous.evidence,
        strategy="title_artist",
        matcher_version="phase2-v1",
    )

    individual = match_decision_to_json(
        source_track=source, target_provider="tidal", decision=ambiguous
    )
    ndjson = match_decisions_to_ndjson(
        (
            MatchDecisionRecord(source, "tidal", matched),
            MatchDecisionRecord(source, "tidal", ambiguous),
        ),
        ambiguous_only=True,
    )

    assert json.loads(individual)["source"]["title"] == "Canción"
    assert ndjson.endswith("\n")
    rows = [json.loads(line) for line in ndjson.splitlines()]
    assert [(row["status"], row["top1_score"]) for row in rows] == [
        ("ambiguous", 0.91)
    ]


def test_export_uses_effective_policy_values_from_the_decision():
    source, decision = _ambiguous_fixture()
    contradictory = replace(
        decision.alternatives[0],
        score=1.0,
        evidence=replace(
            decision.alternatives[0].evidence,
            contradictions=("isrc",),
        ),
    )
    accepted = replace(decision.alternatives[1], score=0.9975)
    decision = replace(
        decision,
        status="matched",
        selected=accepted.track,
        alternatives=(contradictory, accepted),
        evidence=accepted.evidence,
        top1_score=0.9975,
        margin=1.0,
    )

    exported = serialize_match_decision(
        source_track=source,
        target_provider="tidal",
        decision=decision,
    )

    assert (exported["top1_score"], exported["margin"]) == (0.9975, 1.0)
