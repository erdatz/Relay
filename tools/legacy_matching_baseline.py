"""Reproducible Phase 0 measurement of the current matching policies."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import sys
import time
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from spotify_to_tidal.domain.matching.generic import (  # noqa: E402
    SCORE_THRESHOLD as GENERIC_SCORE_THRESHOLD,
    pick_best_candidate,
    score_tokens,
)
from spotify_to_tidal.domain.matching.spotify_tidal import (  # noqa: E402
    is_high_confidence_match,
    match_confidence,
)
from spotify_to_tidal.domain.matching.track_tokens import TrackTokens  # noqa: E402
from spotify_to_tidal.domain.matching.ytmusic_tidal import (  # noqa: E402
    SCORE_THRESHOLD as YTMUSIC_TIDAL_SCORE_THRESHOLD,
    build_query_set,
    score_candidate,
)


LABELS = {"positive", "negative", "ambiguous"}
ROUTES: dict[str, tuple[str, str, str]] = {
    "spotify_to_tidal": ("spotify", "tidal", "spotify_tidal"),
    "ytmusic_to_tidal": ("ytmusic", "tidal", "ytmusic_tidal"),
    "tidal_to_spotify": ("tidal", "spotify", "generic"),
    "ytmusic_to_spotify": ("ytmusic", "spotify", "generic"),
    "tidal_to_ytmusic": ("tidal", "ytmusic", "generic"),
    "spotify_to_ytmusic": ("spotify", "ytmusic", "generic"),
}
DEFAULT_CORPUS_PATH = REPO_ROOT / "tests" / "fixtures" / "matching" / "corpus.v1.json"


def load_corpus(path: str | Path) -> dict[str, Any]:
    """Load and validate the versioned, synthetic matching corpus."""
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


class _Artist:
    def __init__(self, name: str) -> None:
        self.name = name


class _TidalTrack:
    def __init__(self, track: dict[str, Any]) -> None:
        self.id = track["id"]
        self.name = track.get("title") or ""
        self.version = track.get("version") or ""
        self.artists = [_Artist(name) for name in track.get("artists", [])]
        self.artist = self.artists[0] if self.artists else None
        duration_ms = track.get("duration_ms") or 0
        self.duration = duration_ms / 1000 if duration_ms else None
        self.isrc = track.get("isrc") or None


def _render_title(track: dict[str, Any], provider: str) -> str:
    title = track.get("title") or ""
    version = track.get("version") or ""
    if provider != "tidal" and version:
        return f"{title} ({version})"
    return title


def _spotify_track(track: dict[str, Any], track_id: str = "source") -> dict[str, Any]:
    return {
        "id": track.get("id") or track_id,
        "name": _render_title(track, "spotify"),
        "artists": [{"name": name} for name in track.get("artists", [])],
        "external_ids": {"isrc": track["isrc"]} if track.get("isrc") else {},
        "duration_ms": track.get("duration_ms") or 0,
    }


def _tokens(track: dict[str, Any], provider: str, track_id: str) -> TrackTokens:
    return TrackTokens(
        title=_render_title(track, provider),
        artists=tuple(track.get("artists", [])),
        duration_ms=int(track.get("duration_ms") or 0),
        isrc=None if provider == "ytmusic" else track.get("isrc") or None,
        source_id=track.get("id") or track_id,
    )


def _json_score(score: float | None) -> float | str | None:
    if score is None:
        return None
    if math.isinf(score):
        return "Infinity" if score > 0 else "-Infinity"
    return round(score, 6)


def _queries(source: dict[str, Any], source_provider: str, scorer: str) -> list[str]:
    if scorer == "spotify_tidal":
        return []
    return build_query_set(
        _render_title(source, source_provider), list(source.get("artists", []))
    )


def _evaluate_spotify_tidal(case: dict[str, Any]) -> dict[str, Any]:
    source = _spotify_track(case["source"])
    candidate_rows: list[dict[str, Any]] = []
    best_track: _TidalTrack | None = None
    best_score = 0.0
    for raw_candidate in case["candidates"]:
        candidate = _TidalTrack(raw_candidate)
        score, details = match_confidence(candidate, source)
        accepted = is_high_confidence_match(candidate, source)
        candidate_rows.append(
            {
                "candidate_id": raw_candidate["id"],
                "score": _json_score(score),
                "accepted": accepted,
                "signals": details,
            }
        )
        if score > best_score:
            best_score = score
            best_track = candidate
    selected = (
        best_track.id
        if best_track is not None and is_high_confidence_match(best_track, source)
        else None
    )
    return {
        "selected_candidate_id": selected,
        "score": _json_score(best_score if best_track is not None else None),
        "candidates": candidate_rows,
    }


def _evaluate_ytmusic_tidal(case: dict[str, Any]) -> dict[str, Any]:
    source = case["source"]
    source_title = _render_title(source, "ytmusic")
    source_artists = list(source.get("artists", []))
    source_duration = int(source.get("duration_ms") or 0)
    rows: list[dict[str, Any]] = []
    best_id: str | None = None
    best_score: float | None = None
    for raw_candidate in case["candidates"]:
        score = score_candidate(
            _TidalTrack(raw_candidate), source_title, source_artists, source_duration
        )
        rows.append(
            {
                "candidate_id": raw_candidate["id"],
                "score": _json_score(score),
                "accepted": score >= YTMUSIC_TIDAL_SCORE_THRESHOLD,
            }
        )
        if best_score is None or score > best_score:
            best_id = raw_candidate["id"]
            best_score = score
    selected = (
        best_id
        if best_score is not None and best_score >= YTMUSIC_TIDAL_SCORE_THRESHOLD
        else None
    )
    return {
        "selected_candidate_id": selected,
        "score": _json_score(best_score),
        "candidates": rows,
    }


def _evaluate_generic(
    case: dict[str, Any], source_provider: str, target_provider: str
) -> dict[str, Any]:
    source = _tokens(case["source"], source_provider, "source")
    candidates = [
        _tokens(candidate, target_provider, candidate["id"])
        for candidate in case["candidates"]
    ]
    score, selected = pick_best_candidate(source, candidates)
    rows = [
        {
            "candidate_id": candidate.source_id,
            "score": _json_score(candidate_score),
            "accepted": candidate_score >= GENERIC_SCORE_THRESHOLD,
        }
        for candidate in candidates
        for candidate_score in [score_tokens(source, candidate)]
    ]
    return {
        "selected_candidate_id": selected.source_id if selected else None,
        "score": _json_score(score),
        "candidates": rows,
    }


def _evaluate_case(route_name: str, case: dict[str, Any]) -> dict[str, Any]:
    source_provider, target_provider, scorer = ROUTES[route_name]
    if scorer == "spotify_tidal":
        result = _evaluate_spotify_tidal(case)
    elif scorer == "ytmusic_tidal":
        result = _evaluate_ytmusic_tidal(case)
    else:
        result = _evaluate_generic(case, source_provider, target_provider)
    return {
        "case_id": case["id"],
        "label": case["label"],
        "expected_candidate_ids": case["expected_candidate_ids"],
        "queries": _queries(case["source"], source_provider, scorer),
        **result,
    }


def _route_cases(corpus: dict[str, Any], route_name: str) -> list[dict[str, Any]]:
    return [
        case
        for case in corpus["cases"]
        if route_name in case.get("applicable_routes", ROUTES)
    ]


def _metrics(decisions: list[dict[str, Any]]) -> dict[str, Any]:
    true_positive = false_positive = false_negative = true_negative = 0
    for decision in decisions:
        if decision["label"] == "ambiguous":
            continue
        selected = decision["selected_candidate_id"]
        expected = decision["expected_candidate_ids"]
        if expected:
            if selected in expected:
                true_positive += 1
            elif selected is None:
                false_negative += 1
            else:
                false_positive += 1
                false_negative += 1
        elif selected is None:
            true_negative += 1
        else:
            false_positive += 1
    predicted_positive = true_positive + false_positive
    actual_positive = true_positive + false_negative
    not_found = sum(row["selected_candidate_id"] is None for row in decisions)
    return {
        "precision": round(true_positive / predicted_positive, 6)
        if predicted_positive
        else 0.0,
        "recall": round(true_positive / actual_positive, 6)
        if actual_positive
        else 0.0,
        "not_found_percentage": round(100 * not_found / len(decisions), 6),
        "true_positive": true_positive,
        "false_positive": false_positive,
        "false_negative": false_negative,
        "true_negative": true_negative,
        "ambiguous_excluded": sum(
            row["label"] == "ambiguous" for row in decisions
        ),
        "requests_per_track": {
            "value": None,
            "status": "not_observable",
            "reason": "pure scorer baseline does not execute provider searches",
        },
    }


def _latency(
    route_name: str, cases: list[dict[str, Any]], iterations: int
) -> dict[str, Any]:
    if iterations <= 0:
        return {"status": "disabled", "iterations": 0, "sample_count": 0}
    samples_us: list[float] = []
    for _ in range(iterations):
        for case in cases:
            started = time.perf_counter_ns()
            _evaluate_case(route_name, case)
            samples_us.append((time.perf_counter_ns() - started) / 1000)
    ordered = sorted(samples_us)
    p95 = ordered[round(0.95 * (len(ordered) - 1))]
    return {
        "status": "measured",
        "scope": "pure local decision and query derivation; excludes provider I/O",
        "iterations": iterations,
        "sample_count": len(samples_us),
        "median_microseconds": round(statistics.median(samples_us), 3),
        "p95_microseconds": round(p95, 3),
    }


def generate_report(
    corpus: dict[str, Any], *, latency_iterations: int = 200
) -> dict[str, Any]:
    """Measure the existing route policies without SDK/network integration."""
    canonical_corpus = json.dumps(
        corpus, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    route_reports: dict[str, Any] = {}
    for route_name, (source_provider, target_provider, scorer) in ROUTES.items():
        cases = _route_cases(corpus, route_name)
        decisions = [_evaluate_case(route_name, case) for case in cases]
        route_reports[route_name] = {
            "source_provider": source_provider,
            "target_provider": target_provider,
            "legacy_scorer": scorer,
            "metrics": _metrics(decisions),
            "latency": _latency(route_name, cases, latency_iterations),
            "decisions": decisions,
        }
    return {
        "report_schema_version": 1,
        "corpus_schema_version": corpus["schema_version"],
        "corpus_sha256": hashlib.sha256(canonical_corpus).hexdigest(),
        "methodology": {
            "classification": (
                "positive/negative cases only; ambiguous labels are excluded from "
                "precision and recall"
            ),
            "selection": "current scorer threshold and stable first-on-tie behavior",
            "latency": (
                "perf_counter_ns around local scoring, selection, and query "
                "derivation; excludes provider I/O"
            ),
        },
        "routes": route_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS_PATH)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--latency-iterations", type=int, default=200)
    args = parser.parse_args(argv)
    report = generate_report(
        load_corpus(args.corpus), latency_iterations=args.latency_iterations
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
