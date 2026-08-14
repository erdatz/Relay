import json
from copy import deepcopy
from pathlib import Path

from tools.legacy_matching_baseline import generate_report, load_corpus


CORPUS_PATH = (
    Path(__file__).parents[2] / "fixtures" / "matching" / "corpus.v1.json"
)
BASELINE_PATH = CORPUS_PATH.with_name("legacy-baseline.v1.json")


def test_versioned_corpus_covers_approved_phase_zero_cases():
    corpus = load_corpus(CORPUS_PATH)

    assert corpus["schema_version"] == 1
    assert {case["label"] for case in corpus["cases"]} == {
        "positive",
        "negative",
        "ambiguous",
    }
    covered_tags = {
        tag for case in corpus["cases"] for tag in case.get("tags", [])
    }
    assert {
        "substring",
        "artist_stopword",
        "isrc_conflict",
        "tie",
        "alive",
        "short_artist_prefix",
        "unicode_cjk",
        "accents",
        "featured_artist",
        "remaster",
        "live",
        "remix",
        "acoustic",
        "instrumental",
        "cover",
        "common_title",
        "missing_metadata",
        "duration_mismatch",
    } <= covered_tags


def test_baseline_reports_all_legacy_routes_without_inventing_network_metrics():
    report = generate_report(load_corpus(CORPUS_PATH), latency_iterations=0)

    assert report["report_schema_version"] == 1
    assert set(report["routes"]) == {
        "spotify_to_tidal",
        "ytmusic_to_tidal",
        "tidal_to_spotify",
        "ytmusic_to_spotify",
        "tidal_to_ytmusic",
        "spotify_to_ytmusic",
    }
    for route in report["routes"].values():
        assert route["metrics"]["precision"] is not None
        assert route["metrics"]["recall"] is not None
        assert route["metrics"]["not_found_percentage"] is not None
        assert route["metrics"]["requests_per_track"] == {
            "value": None,
            "status": "not_observable",
            "reason": "pure scorer baseline does not execute provider searches",
        }
        assert route["latency"]["status"] == "disabled"


def test_baseline_captures_confirmed_legacy_decisions_and_query_bug():
    report = generate_report(load_corpus(CORPUS_PATH), latency_iterations=0)
    generic = {
        row["case_id"]: row
        for row in report["routes"]["tidal_to_spotify"]["decisions"]
    }

    assert generic["substring_in_shine"]["selected_candidate_id"] == "shine"
    assert (
        generic["artist_stopword_beatles_ventures"]["selected_candidate_id"]
        == "ventures"
    )
    assert generic["conflicting_isrc"]["selected_candidate_id"] == "conflict"
    assert generic["equal_score_tie"]["selected_candidate_id"] == "tie-first"
    assert "frica A" in generic["short_artist_a_africa"]["queries"]


def test_versioned_baseline_matches_current_legacy_decisions_and_metrics():
    snapshot = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    current = generate_report(load_corpus(CORPUS_PATH), latency_iterations=0)

    assert all(
        route["latency"]["status"] == "measured"
        for route in snapshot["routes"].values()
    )
    stable_snapshot = deepcopy(snapshot)
    stable_current = deepcopy(current)
    for route in stable_snapshot["routes"].values():
        route.pop("latency")
    for route in stable_current["routes"].values():
        route.pop("latency")
    assert stable_current == stable_snapshot
