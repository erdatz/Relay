"""Contract tests for the Phase 4 calibration harness."""

from __future__ import annotations

import json
from pathlib import Path

from tools.calibrate_matching import (
    POLICY_GRID,
    evaluate_case,
    load_corpus,
    metrics_for_cases,
    select_best_policy,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
TRAIN_PATH = REPO_ROOT / "tests" / "fixtures" / "matching" / "corpus.train.v1.json"
VALIDATION_PATH = REPO_ROOT / "tests" / "fixtures" / "matching" / "corpus.v1.json"


def _paths():
    return load_corpus(TRAIN_PATH), load_corpus(VALIDATION_PATH)


def test_train_corpus_is_valid_and_stratified():
    train = load_corpus(TRAIN_PATH)
    labels = [case["label"] for case in train["cases"]]
    assert len(train["cases"]) >= 30
    assert all(label in {"positive", "negative", "ambiguous"} for label in labels)
    assert labels.count("positive") >= 10
    assert labels.count("negative") >= 10
    assert labels.count("ambiguous") >= 2


def test_train_and_validation_case_ids_do_not_overlap():
    train = load_corpus(TRAIN_PATH)
    validation = load_corpus(VALIDATION_PATH)
    train_ids = {case["id"] for case in train["cases"]}
    validation_ids = {case["id"] for case in validation["cases"]}
    assert train_ids.isdisjoint(validation_ids)


def test_policy_grid_contains_the_phase1_defaults():
    defaults = {
        "title_weight": 0.5,
        "artist_weight": 0.35,
        "duration_weight": 0.15,
        "minimum_score": 0.88,
        "minimum_title_score": 0.85,
        "minimum_artist_score": 0.8,
        "minimum_margin": 0.08,
        "minimum_evidence_families": 2,
    }
    assert defaults in POLICY_GRID


def test_evaluate_case_classifies_positive_negative_and_ambiguous():
    train = load_corpus(TRAIN_PATH)
    by_id = {case["id"]: case for case in train["cases"]}

    positive = evaluate_case(by_id["train_exact_metadata"])
    negative = evaluate_case(by_id["train_isrc_conflict"])
    ambiguous = evaluate_case(by_id["train_ambiguous_tight_margin"])

    assert positive["selected_id"] == "exact"
    assert negative["selected_id"] is None
    assert ambiguous["selected_id"] is None
    assert ambiguous["status"] == "ambiguous"


def test_metrics_are_deterministic_and_count_errors():
    train = load_corpus(TRAIN_PATH)
    first = metrics_for_cases(train["cases"])
    second = metrics_for_cases(train["cases"])
    assert first == second
    assert first["ambiguous_excluded"] >= 2
    assert first["true_positive"] >= 10
    assert "precision" in first and "recall" in first


def test_select_best_policy_returns_the_top_scoring_configuration():
    train = load_corpus(TRAIN_PATH)
    small_grid = (
        {
            "title_weight": 0.5,
            "artist_weight": 0.35,
            "duration_weight": 0.15,
            "minimum_score": 0.88,
            "minimum_title_score": 0.85,
            "minimum_artist_score": 0.8,
            "minimum_margin": 0.08,
            "minimum_evidence_families": 2,
        },
        {
            "title_weight": 0.45,
            "artist_weight": 0.4,
            "duration_weight": 0.15,
            "minimum_score": 0.9,
            "minimum_title_score": 0.88,
            "minimum_artist_score": 0.85,
            "minimum_margin": 0.1,
            "minimum_evidence_families": 3,
        },
    )
    best = select_best_policy(train["cases"], grid=small_grid)
    assert best is not None
    best_policy = best["policy"]
    assert isinstance(best_policy["minimum_score"], float)
    assert best["metrics"]["false_positive"] == 0
    assert best["metrics"]["ambiguous_resolved"] == 0
    assert best["metrics"]["recall"] == 1.0


def test_default_policy_passes_the_validation_corpus_labels():
    validation = load_corpus(VALIDATION_PATH)
    metrics = metrics_for_cases(validation["cases"])
    assert metrics["false_positive"] == 0
    assert metrics["true_negative"] == len(validation["cases"]) - (
        metrics["true_positive"] + metrics["ambiguous_excluded"]
    )
