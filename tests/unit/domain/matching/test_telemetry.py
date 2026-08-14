import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from spotify_to_tidal.domain.matching import MatchTelemetryCollector
from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    MatchDecision,
    MatchEvidence,
    RankedCandidate,
    TrackIdentity,
)


def _ambiguous_decision() -> tuple[TrackIdentity, MatchDecision]:
    source = TrackIdentity("spotify", "source-1", "Song", ("Artist",))
    evidence = MatchEvidence(1.0, 1.0, None, None, True, ("title", "artist"), ())
    first = RankedCandidate(
        CatalogTrack("tidal", "target-1", "Song", ("Artist",)), 0.91, evidence
    )
    second = RankedCandidate(
        CatalogTrack("tidal", "target-2", "Song", ("Artist",)), 0.89, evidence
    )
    return source, MatchDecision(
        "ambiguous",
        None,
        (first, second),
        evidence,
        "title_artist",
        "phase2-v1",
        top1_score=0.91,
        margin=0.02,
    )


def test_collector_snapshots_track_observations_and_aggregates():
    source, decision = _ambiguous_decision()
    collector = MatchTelemetryCollector()

    observation_id = collector.record(
        source_track=source,
        target_provider="tidal",
        decision=decision,
        unique_candidates=7,
        latency_ms=12.5,
        stop_reason="margin_below_threshold",
    )
    collector.update_sdk_calls(observation_id, sdk_calls=3)

    snapshot = collector.snapshot()

    assert snapshot.by_route == {"spotify->tidal": 1}
    assert snapshot.by_status == {"ambiguous": 1}
    assert snapshot.by_strategy == {"title_artist": 1}
    assert snapshot.observations[0].as_dict() == {
        "source_provider": "spotify",
        "source_id": "source-1",
        "target_provider": "tidal",
        "status": "ambiguous",
        "strategy": "title_artist",
        "matcher_version": "phase2-v1",
        "sdk_calls": 3,
        "unique_candidates": 7,
        "top1_score": 0.91,
        "margin": 0.02,
        "latency_ms": 12.5,
        "stop_reason": "margin_below_threshold",
    }
    assert snapshot.as_dict() == {
        "observations": [snapshot.observations[0].as_dict()],
        "by_route": {"spotify->tidal": 1},
        "by_status": {"ambiguous": 1},
        "by_strategy": {"title_artist": 1},
    }


def test_collector_rejects_negative_measurements():
    source, decision = _ambiguous_decision()
    collector = MatchTelemetryCollector()

    with pytest.raises(ValueError, match="unique_candidates"):
        collector.record(
            source_track=source,
            target_provider="tidal",
            decision=decision,
            unique_candidates=-1,
            latency_ms=1,
            stop_reason="invalid",
        )

    observation_id = collector.record(
        source_track=source,
        target_provider="tidal",
        decision=decision,
        unique_candidates=1,
        latency_ms=1,
        stop_reason="margin_below_threshold",
    )
    with pytest.raises(ValueError, match="sdk_calls"):
        collector.update_sdk_calls(observation_id, sdk_calls=-1)


def test_snapshot_uses_effective_policy_values_from_the_decision():
    source, decision = _ambiguous_decision()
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
    collector = MatchTelemetryCollector()

    collector.record(
        source_track=source,
        target_provider="tidal",
        decision=decision,
        unique_candidates=2,
        latency_ms=1,
        stop_reason="accepted",
    )

    observation = collector.snapshot().observations[0]
    assert (observation.top1_score, observation.margin) == (0.9975, 1.0)


def test_workers_preserve_observations_updates_and_consistent_snapshots():
    worker_count = 8
    tracks_per_worker = 20
    start = threading.Barrier(worker_count)
    collector = MatchTelemetryCollector()
    source, decision = _ambiguous_decision()

    def yield_at_line_boundaries(frame, event, argument):
        if event == "line":
            time.sleep(0)
        return yield_at_line_boundaries

    def collect(worker_index: int):
        start.wait()
        snapshots = []
        for offset in range(tracks_per_worker):
            track_index = worker_index * tracks_per_worker + offset
            observation_id = collector.record(
                source_track=replace(source, native_id=f"source-{track_index}"),
                target_provider="tidal",
                decision=decision,
                unique_candidates=2,
                latency_ms=1,
                stop_reason="margin_below_threshold",
            )
            collector.update_sdk_calls(observation_id, sdk_calls=track_index)
            snapshots.append(collector.snapshot())
        return snapshots

    previous_trace = threading.gettrace()
    threading.settrace(yield_at_line_boundaries)
    try:
        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            concurrent_snapshots = [
                snapshot
                for snapshots in executor.map(collect, range(worker_count))
                for snapshot in snapshots
            ]
    finally:
        threading.settrace(previous_trace)

    final_snapshot = collector.snapshot()
    expected_sdk_calls = {
        f"source-{index}": index
        for index in range(worker_count * tracks_per_worker)
    }
    observed_sdk_calls = {
        observation.source_id: observation.sdk_calls
        for observation in final_snapshot.observations
    }

    assert observed_sdk_calls == expected_sdk_calls
    assert all(
        len(snapshot.observations)
        == sum(snapshot.by_route.values())
        == sum(snapshot.by_status.values())
        == sum(snapshot.by_strategy.values())
        for snapshot in concurrent_snapshots
    )
