from __future__ import annotations

import asyncio
import json
from pathlib import Path

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackIdentity,
    TrackMatchingEngine,
)


CORPUS_PATH = (
    Path(__file__).parents[3] / "fixtures" / "matching" / "corpus.v1.json"
)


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


def test_corpus_v1_respects_precision_first_labels_and_exports_ambiguity():
    corpus = json.loads(CORPUS_PATH.read_text(encoding="utf-8"))
    failures: list[str] = []
    for case in corpus["cases"]:
        candidates = [_candidate(raw) for raw in case["candidates"]]
        adapter = InMemoryCatalogAdapter(
            "tidal",
            candidates,
            capabilities=CatalogCapabilities(supports_isrc_search=True),
        )
        decision = asyncio.run(
            TrackMatchingEngine({"tidal": adapter}).find_match(
                _source(case["source"]), "tidal"
            )
        )
        selected_id = decision.selected.native_id if decision.selected else None
        alternative_ids = {ranked.track.native_id for ranked in decision.alternatives}
        expected_ids = set(case["expected_candidate_ids"])
        if case["label"] == "positive" and (
            decision.status not in {"exact", "matched"}
            or selected_id not in expected_ids
        ):
            failures.append(f"{case['id']}: {decision.status}/{selected_id}")
        elif case["label"] == "negative" and decision.status in {
            "exact",
            "matched",
        }:
            failures.append(f"{case['id']}: auto-accepted {selected_id}")
        elif case["label"] == "ambiguous" and (
            decision.status != "ambiguous" or not expected_ids <= alternative_ids
        ):
            failures.append(
                f"{case['id']}: {decision.status}/{sorted(alternative_ids)}"
            )

    assert failures == []
