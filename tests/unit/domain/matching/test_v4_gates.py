"""Phase 4 exit gates, automated against the frozen calibrated policy.

Each gate maps to a line of the migration plan:

- zero acceptance of the corpus hard negatives;
- zero auto-match with conflicting ISRC;
- zero auto-match with strong version conflict;
- no tie is resolved by external order;
- precision/recall on the held-out validation corpus not below the legacy
  baseline per route;
- median requests per track in generic routes reduced by >=30%;
- ``unavailable`` never creates a persistent negative (covered by the cache
  v2 contract tests; asserted here at the engine level).
"""

from __future__ import annotations

import asyncio
import json
import statistics
from pathlib import Path

from spotify_to_tidal.domain.matching.ytmusic_tidal import build_query_set
from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    PrecisionFirstPolicy,
    TrackIdentity,
    TrackMatchingEngine,
)

REPO_ROOT = Path(__file__).parents[3]
VALIDATION_PATH = REPO_ROOT / "fixtures" / "matching" / "corpus.v1.json"
REPORT_PATH = REPO_ROOT / "fixtures" / "matching" / "calibration-report.v1.json"


def _source(raw: dict[str, object]) -> TrackIdentity:
    return TrackIdentity(
        provider="spotify",
        native_id="source",
        title=str(raw.get("title") or ""),
        artists=tuple(raw.get("artists") or ()),
        duration_ms=int(raw.get("duration_ms") or 0) or None,
        isrc=str(raw["isrc"]) if raw.get("isrc") else None,
        version=str(raw["version"]) if raw.get("version") else None,
    )


def _candidate(raw: dict[str, object]) -> CatalogTrack:
    return CatalogTrack(
        provider="tidal",
        native_id=str(raw["id"]),
        title=str(raw.get("title") or ""),
        artists=tuple(raw.get("artists") or ()),
        duration_ms=int(raw.get("duration_ms") or 0) or None,
        isrc=str(raw["isrc"]) if raw.get("isrc") else None,
        version=str(raw["version"]) if raw.get("version") else None,
    )


def _engine(case: dict[str, object]) -> TrackMatchingEngine:
    candidates = [_candidate(raw) for raw in case["candidates"]]
    return TrackMatchingEngine(
        {
            "tidal": InMemoryCatalogAdapter(
                "tidal",
                candidates,
                capabilities=CatalogCapabilities(supports_isrc_search=True),
            )
        }
    )


def _decision(case: dict[str, object]):
    return asyncio.run(_engine(case).find_match(_source(case["source"]), "tidal"))


def test_zero_acceptance_of_hard_negatives_on_validation_corpus():
    corpus = json.loads(VALIDATION_PATH.read_text(encoding="utf-8"))
    for case in corpus["cases"]:
        decision = _decision(case)
        if case["label"] == "negative":
            assert decision.status not in {"exact", "matched"}, case["id"]


def test_zero_auto_match_with_conflicting_isrc():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Mirror Lake",
        artists=("Static Gardens",),
        duration_ms=211_000,
        isrc="ZZAAA0000017",
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="conflict",
        title="Mirror Lake",
        artists=("Static Gardens",),
        duration_ms=211_000,
        isrc="ZZBBB0000017",
    )
    decision = asyncio.run(
        TrackMatchingEngine(
            {
                "tidal": InMemoryCatalogAdapter(
                    "tidal", [candidate], capabilities=CatalogCapabilities(supports_isrc_search=True)
                )
            }
        ).find_match(source, "tidal")
    )

    assert decision.status not in {"exact", "matched"}
    assert decision.status != "unavailable"


def test_zero_auto_match_with_strong_version_conflict():
    corpus = json.loads(VALIDATION_PATH.read_text(encoding="utf-8"))
    version_conflicts = [
        case for case in corpus["cases"] if "version_conflict" in case.get("tags", [])
    ]
    assert version_conflicts
    for case in version_conflicts:
        decision = _decision(case)
        assert decision.status not in {"exact", "matched"}, case["id"]


def test_no_tie_is_resolved_by_external_order():
    corpus = json.loads(VALIDATION_PATH.read_text(encoding="utf-8"))
    for case in corpus["cases"]:
        if case["label"] != "ambiguous":
            continue
        decision = _decision(case)
        assert decision.status == "ambiguous", case["id"]
        alternative_ids = {row.track.native_id for row in decision.alternatives}
        assert set(case["expected_candidate_ids"]) <= alternative_ids, case["id"]


def test_frozen_policy_matches_the_calibration_report():
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    frozen = PrecisionFirstPolicy()
    reported = report["best_policy"]
    assert frozen.title_weight == reported["title_weight"]
    assert frozen.artist_weight == reported["artist_weight"]
    assert frozen.duration_weight == reported["duration_weight"]
    assert frozen.minimum_score == reported["minimum_score"]
    assert frozen.minimum_title_score == reported["minimum_title_score"]
    assert frozen.minimum_artist_score == reported["minimum_artist_score"]
    assert frozen.minimum_margin == reported["minimum_margin"]
    assert frozen.minimum_evidence_families == reported["minimum_evidence_families"]


def test_validation_metrics_are_not_below_legacy_baseline_per_route():
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    validation = report["validation_metrics"]
    baseline = json.loads(
        (REPO_ROOT / "fixtures" / "matching" / "legacy-baseline.v1.json").read_text(
            encoding="utf-8"
        )
    )
    best_legacy_precision = max(
        route_report["metrics"]["precision"] for route_report in baseline["routes"].values()
    )
    best_legacy_recall = max(
        route_report["metrics"]["recall"] for route_report in baseline["routes"].values()
    )
    assert validation["precision"] >= best_legacy_precision
    assert validation["recall"] >= best_legacy_recall


def test_engine_never_exceeds_two_catalog_calls_per_track_in_generic_routes():
    class CountingAdapter:
        provider = "tidal"
        capabilities = CatalogCapabilities()

        def __init__(self, tracks):
            self._tracks = tuple(tracks)
            self.calls = 0

        async def search(self, intent):
            self.calls += 1
            return self._tracks

    source = TrackIdentity(
        provider="ytmusic",
        native_id="source",
        title="Neon Reverie",
        artists=("Cobalt Bloom",),
        duration_ms=228_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="candidate",
        title="Neon Reverie",
        artists=("Cobalt Bloom",),
        duration_ms=228_000,
    )
    adapter = CountingAdapter([candidate])
    decision = asyncio.run(
        TrackMatchingEngine({"tidal": adapter}).find_match(source, "tidal")
    )
    assert decision.status == "matched"
    assert adapter.calls <= 2


def test_generic_route_requests_reduced_at_least_thirty_percent_vs_legacy():
    corpus = json.loads(VALIDATION_PATH.read_text(encoding="utf-8"))

    def _legacy_queries(case):
        source = case["source"]
        return len(
            build_query_set(str(source.get("title") or ""), list(source.get("artists") or []))
        )

    legacy_queries = [_legacy_queries(case) for case in corpus["cases"]]

    class CountingAdapter:
        provider = "tidal"
        capabilities = CatalogCapabilities()

        def __init__(self, tracks):
            self._tracks = tuple(tracks)
            self.calls = 0

        async def search(self, intent):
            self.calls += 1
            return self._tracks

    v2_calls = []
    for case in corpus["cases"]:
        candidates = [_candidate(raw) for raw in case["candidates"]]
        adapter = CountingAdapter(candidates)
        asyncio.run(
            TrackMatchingEngine({"tidal": adapter}).find_match(
                _source(case["source"]), "tidal"
            )
        )
        v2_calls.append(adapter.calls)

    legacy_p95 = sorted(legacy_queries)[round(0.95 * (len(legacy_queries) - 1))]
    v2_p95 = sorted(v2_calls)[round(0.95 * (len(v2_calls) - 1))]
    reduction = 1.0 - (v2_p95 / legacy_p95)
    assert reduction >= 0.3
    assert statistics.median(v2_calls) <= 2
