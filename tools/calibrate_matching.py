"""Phase 4 calibration harness.

Grid-searches ``PrecisionFirstPolicy`` parameters against a labeled
training corpus using the real ``TrackMatchingEngine`` (parity by
construction), then validates the best policy on a held-out corpus that
did not participate in the search.

Usage::

    python -m tools.calibrate_matching \
        --train tests/fixtures/matching/corpus.train.v1.json \
        --validation tests/fixtures/matching/corpus.v1.json \
        --output tests/fixtures/matching/calibration-report.v1.json
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from spotify_to_tidal.domain.matching.v2 import (  # noqa: E402
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    PrecisionFirstPolicy,
    TrackIdentity,
    TrackMatchingEngine,
)

LABELS = {"positive", "negative", "ambiguous"}
DEFAULT_TRAIN = (
    REPO_ROOT / "tests" / "fixtures" / "matching" / "corpus.train.v1.json"
)
DEFAULT_VALIDATION = (
    REPO_ROOT / "tests" / "fixtures" / "matching" / "corpus.v1.json"
)

# ---------------------------------------------------------------------------
# Search space. The phase1 defaults are always included so the search is
# guaranteed to contain the current production policy.
# ---------------------------------------------------------------------------
_W = (0.45, 0.35, 0.20), (0.50, 0.35, 0.15), (0.55, 0.30, 0.15), (0.60, 0.30, 0.10)
_SCORES = (0.85, 0.88, 0.90)
_TITLES = (0.80, 0.85, 0.88)
_ARTISTS = (0.75, 0.80, 0.85)
_MARGINS = (0.05, 0.08, 0.10)
_FAMILIES = (2, 3)

POLICY_GRID: tuple[dict[str, float | int], ...] = tuple(
    {
        "title_weight": title_w,
        "artist_weight": artist_w,
        "duration_weight": duration_w,
        "minimum_score": minimum_score,
        "minimum_title_score": minimum_title,
        "minimum_artist_score": minimum_artist,
        "minimum_margin": margin,
        "minimum_evidence_families": families,
    }
    for title_w, artist_w, duration_w in _W
    for minimum_score in _SCORES
    for minimum_title in _TITLES
    for minimum_artist in _ARTISTS
    for margin in _MARGINS
    for families in _FAMILIES
)


def load_corpus(path: str | Path) -> dict[str, Any]:
    """Load and validate a versioned matching corpus (schema compatible with
    ``tools.legacy_matching_baseline``)."""
    corpus = json.loads(Path(path).read_text(encoding="utf-8"))
    if corpus.get("schema_version") != 1:
        raise ValueError("unsupported matching corpus schema")
    cases = corpus.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError("matching corpus must contain cases")
    seen_ids: set[str] = set()
    for case in cases:
        case_id = case.get("id")
        if not case_id or case_id in seen_ids:
            raise ValueError(f"missing or duplicate case id: {case_id!r}")
        seen_ids.add(case_id)
        if case.get("label") not in LABELS:
            raise ValueError(f"invalid label for {case_id}")
        if not isinstance(case.get("source"), dict):
            raise ValueError(f"missing source for {case_id}")
        if not isinstance(case.get("candidates"), list):
            raise ValueError(f"missing candidates for {case_id}")
        expected = case.get("expected_candidate_ids")
        if not isinstance(expected, list):
            raise ValueError(f"missing expected_candidate_ids for {case_id}")
    return corpus


def _source(raw: dict[str, object]) -> TrackIdentity:
    return TrackIdentity(
        provider="spotify",
        native_id="source",
        title=str(raw.get("title") or ""),
        artists=tuple(raw.get("artists") or ()),
        duration_ms=int(raw.get("duration_ms") or 0) or None,
        isrc=str(raw["isrc"]) if raw.get("isrc") else None,
        version=str(raw["version"]) if raw.get("version") else None,
        album=str(raw["album"]) if raw.get("album") else None,
        track_number=int(raw["track_number"]) if raw.get("track_number") else None,
        year=int(raw["year"]) if raw.get("year") else None,
        metadata_quality=str(raw.get("metadata_quality") or "standard"),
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
        album=str(raw["album"]) if raw.get("album") else None,
        track_number=int(raw["track_number"]) if raw.get("track_number") else None,
        year=int(raw["year"]) if raw.get("year") else None,
        metadata_quality=str(raw.get("metadata_quality") or "standard"),
    )


def evaluate_case(
    case: dict[str, Any],
    policy: PrecisionFirstPolicy | None = None,
) -> dict[str, Any]:
    """Run the real engine on one corpus case and classify the outcome."""
    candidates = [_candidate(raw) for raw in case["candidates"]]
    adapter = InMemoryCatalogAdapter(
        "tidal",
        candidates,
        capabilities=CatalogCapabilities(supports_isrc_search=True),
    )
    engine = TrackMatchingEngine({"tidal": adapter}, policy=policy)
    decision = asyncio.run(engine.find_match(_source(case["source"]), "tidal"))
    selected_id = decision.selected.native_id if decision.selected else None
    return {
        "case_id": case["id"],
        "label": case["label"],
        "expected_candidate_ids": case["expected_candidate_ids"],
        "status": decision.status,
        "selected_id": selected_id,
        "top1_score": decision.top1_score,
        "margin": decision.margin,
        "alternatives": [row.track.native_id for row in decision.alternatives],
    }


def metrics_for_cases(
    cases: list[dict[str, Any]],
    policy: PrecisionFirstPolicy | None = None,
) -> dict[str, Any]:
    """Precision/recall over positive/negative cases; ambiguous excluded.

    Mirrors ``tools.legacy_matching_baseline._metrics`` so the calibrated
    policy can be compared with the legacy baseline per route.
    """
    true_positive = false_positive = false_negative = true_negative = 0
    ambiguous_excluded = 0
    ambiguous_resolved = 0
    accepted_hard_negatives: list[str] = []
    resolved_ambiguities: list[str] = []
    decisions: list[dict[str, Any]] = []
    for case in cases:
        decision = evaluate_case(case, policy)
        decisions.append(decision)
        if decision["label"] == "ambiguous":
            ambiguous_excluded += 1
            if decision["status"] in {"exact", "matched"}:
                ambiguous_resolved += 1
                resolved_ambiguities.append(decision["case_id"])
            continue
        selected = decision["selected_id"]
        expected = decision["expected_candidate_ids"]
        if expected:
            if selected in expected:
                true_positive += 1
            elif selected is None:
                false_negative += 1
            else:
                false_positive += 1
                false_negative += 1
                accepted_hard_negatives.append(decision["case_id"])
        elif selected is None:
            true_negative += 1
        else:
            false_positive += 1
            accepted_hard_negatives.append(decision["case_id"])
    predicted_positive = true_positive + false_positive
    actual_positive = true_positive + false_negative
    return {
        "precision": round(true_positive / predicted_positive, 6)
        if predicted_positive
        else 1.0,
        "recall": round(true_positive / actual_positive, 6)
        if actual_positive
        else 1.0,
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": true_negative,
        "ambiguous_excluded": ambiguous_excluded,
        "ambiguous_resolved": ambiguous_resolved,
        "resolved_ambiguities": resolved_ambiguities,
        "accepted_hard_negatives": accepted_hard_negatives,
        "decisions": decisions,
    }


def _fitness(
    metrics: dict[str, Any],
    parameters: dict[str, float | int],
) -> tuple[int, int, float, float, float]:
    """Precision-first ordering with tie protection.

    - false positives rank worst (never auto-accept a hard negative);
    - auto-resolving a labeled ambiguity violates the no-ties gate, so it
      ranks below any policy that keeps it ambiguous;
    - among policies with identical measured performance, the *most
      conservative* one wins (higher score/title/artist/margin gates), so
      the search never relaxes a threshold without evidence for it.
    """
    strictness = float(
        parameters["minimum_score"]
        + parameters["minimum_title_score"]
        + parameters["minimum_artist_score"]
        + parameters["minimum_margin"]
        + parameters["minimum_evidence_families"] * 0.1
    )
    return (
        -metrics["false_positive"],
        -metrics["ambiguous_resolved"],
        metrics["precision"],
        metrics["recall"],
        strictness,
    )


def select_best_policy(
    cases: list[dict[str, Any]],
    grid: tuple[dict[str, float | int], ...] = POLICY_GRID,
) -> dict[str, Any] | None:
    """Pick the grid configuration with the best fitness on the training set."""
    best: dict[str, Any] | None = None
    best_fitness: tuple[int, int, float, float, float] | None = None
    for parameters in grid:
        metrics = metrics_for_cases(cases, PrecisionFirstPolicy(**parameters))
        fitness = _fitness(metrics, parameters)
        if best_fitness is None or fitness > best_fitness:
            best = {
                "policy": dict(parameters),
                "metrics": metrics,
            }
            best_fitness = fitness
    return best


def generate_report(
    train_cases: list[dict[str, Any]],
    validation_cases: list[dict[str, Any]],
) -> dict[str, Any]:
    """Calibrate on train, validate on a held-out set, and report both."""
    best = select_best_policy(train_cases)
    if best is None:
        raise ValueError("policy grid must not be empty")
    policy = PrecisionFirstPolicy(**best["policy"])
    validation_metrics = metrics_for_cases(validation_cases, policy)
    canonical_train = json.dumps(
        train_cases, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    canonical_validation = json.dumps(
        validation_cases, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return {
        "report_schema_version": 1,
        "phase": 4,
        "methodology": {
            "search": "exhaustive grid over PrecisionFirstPolicy parameters",
            "fitness": (
                "lexicographic: fewer false positives, then fewer resolved "
                "ambiguities, then higher precision, then higher recall; ties "
                "broken by policy strictness so thresholds never relax without "
                "evidence"
            ),
            "validation": (
                "held-out corpus that did not participate in the grid search"
            ),
            "engine": "TrackMatchingEngine with InMemoryCatalogAdapter, "
            "ISRC capability enabled; parity with production by construction",
        },
        "train_sha256": hashlib.sha256(canonical_train).hexdigest(),
        "validation_sha256": hashlib.sha256(canonical_validation).hexdigest(),
        "grid_size": len(POLICY_GRID),
        "best_policy": best["policy"],
        "train_metrics": best["metrics"],
        "validation_metrics": validation_metrics,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=DEFAULT_TRAIN)
    parser.add_argument("--validation", type=Path, default=DEFAULT_VALIDATION)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    report = generate_report(
        load_corpus(args.train)["cases"],
        load_corpus(args.validation)["cases"],
    )
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    else:
        sys.stdout.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
