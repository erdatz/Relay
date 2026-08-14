from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    TrackIdentity,
    TrackMatchingEngine,
)
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)


def test_runner_collects_an_agreement_without_becoming_the_authority():
    source = TrackIdentity(
        provider="tidal",
        native_id="tidal-source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    target = CatalogTrack(
        provider="spotify",
        native_id="spotify-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine(
            {"spotify": InMemoryCatalogAdapter("spotify", [target])}
        ),
        collector,
    )

    comparison = asyncio.run(
        runner.observe(
            source_track=source,
            target_provider="spotify",
            legacy_target_id="spotify-target",
        )
    )

    assert comparison is not None
    assert comparison.legacy_status == "matched"
    assert comparison.legacy_target_id == "spotify-target"
    assert comparison.v2_status == "matched"
    assert comparison.v2_target_id == "spotify-target"
    assert comparison.disagreement == "agreement"
    assert collector.snapshot().comparisons == (comparison,)


def test_runner_records_catalog_errors_instead_of_raising():
    class BrokenCatalogAdapter:
        provider = "spotify"
        capabilities = CatalogCapabilities()

        async def search(self, _intent):
            raise RuntimeError(
                "https://catalog.example/search?access_token=secret-token"
            )

    source = TrackIdentity(
        provider="ytmusic",
        native_id="youtube-source",
        title="Golden Hour",
        artists=("North Harbor",),
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine({"spotify": BrokenCatalogAdapter()}), collector
    )

    comparison = asyncio.run(
        runner.observe(
            source_track=source,
            target_provider="spotify",
            legacy_target_id="spotify-legacy",
        )
    )

    assert comparison is not None
    assert comparison.v2_status == "error"
    assert comparison.v2_target_id is None
    assert comparison.disagreement == "shadow_error"
    assert comparison.error == "RuntimeError"
    assert collector.snapshot().comparisons == (comparison,)
    assert "secret-token" not in collector.snapshot().to_ndjson()


def test_runner_normalizes_integer_legacy_ids_before_comparing_and_exporting():
    source = TrackIdentity(
        provider="spotify",
        native_id="spotify-source",
        title="Golden Hour",
        artists=("North Harbor",),
    )
    target = CatalogTrack(
        provider="tidal",
        native_id="123",
        title="Golden Hour",
        artists=("North Harbor",),
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine({"tidal": InMemoryCatalogAdapter("tidal", [target])}),
        collector,
    )

    comparison = asyncio.run(
        runner.observe(
            source_track=source,
            target_provider="tidal",
            legacy_target_id=123,
        )
    )

    assert comparison is not None
    assert comparison.legacy_target_id == "123"
    assert comparison.v2_target_id == "123"
    assert comparison.disagreement == "agreement"
    assert json.loads(collector.snapshot().to_ndjson())["legacy"]["target_id"] == "123"


def test_collector_snapshot_exports_comparisons_as_ndjson():
    source = TrackIdentity(
        provider="tidal",
        native_id="tidal-source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
        isrc="ZZAAA0000001",
        version="Acoustic",
        featured_artists=("Mica Stone",),
        album="Signals",
        track_number=3,
        year=2024,
        metadata_quality="high",
    )
    target = CatalogTrack(
        provider="spotify",
        native_id="spotify-v2",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
        isrc="ZZAAA0000001",
        version="Acoustic",
        featured_artists=("Mica Stone",),
        album="Signals Deluxe",
        track_number=4,
        year=2025,
        metadata_quality="high",
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine(
            {"spotify": InMemoryCatalogAdapter("spotify", [target])}
        ),
        collector,
    )
    asyncio.run(
        runner.observe(
            source_track=source,
            target_provider="spotify",
            legacy_target_id="spotify-legacy",
        )
    )

    exported = json.loads(collector.snapshot().to_ndjson())

    assert exported["route"] == "tidal->spotify"
    assert exported["source_id"] == "tidal-source"
    assert exported["source"] == {
        "provider": "tidal",
        "native_id": "tidal-source",
        "title": "Golden Hour",
        "artists": ["North Harbor"],
        "featured_artists": ["Mica Stone"],
        "duration_ms": 201_000,
        "isrc": "ZZAAA0000001",
        "version": "Acoustic",
        "album": "Signals",
        "track_number": 3,
        "year": 2024,
        "metadata_quality": "high",
    }
    assert exported["legacy"] == {
        "status": "matched",
        "target_id": "spotify-legacy",
    }
    assert exported["v2"]["status"] == "exact"
    assert exported["v2"]["target_id"] == "spotify-v2"
    assert exported["v2"]["matcher_version"] == "phase4-v1"
    assert exported["v2"]["strategy"] == "title_artist"
    assert exported["v2"]["evidence"]["title_score"] == 1.0
    assert exported["v2"]["top_candidates"] == [
        {
            "score": 1.0,
            "evidence": exported["v2"]["evidence"],
            "track": {
                "provider": "spotify",
                "native_id": "spotify-v2",
                "title": "Golden Hour",
                "artists": ["North Harbor"],
                "featured_artists": ["Mica Stone"],
                "duration_ms": 201_000,
                "isrc": "ZZAAA0000001",
                "version": "Acoustic",
                "album": "Signals Deluxe",
                "track_number": 4,
                "year": 2025,
                "metadata_quality": "high",
            },
        }
    ]
    assert exported["disagreement"] == "candidate_disagreement"


def test_runner_and_collector_keep_concurrent_observations_isolated():
    source = TrackIdentity(
        provider="ytmusic",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    target = CatalogTrack(
        provider="spotify",
        native_id="spotify-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine(
            {"spotify": InMemoryCatalogAdapter("spotify", [target])}
        ),
        collector,
    )

    def observe(index: int):
        return asyncio.run(
            runner.observe(
                source_track=replace(source, native_id=f"source-{index}"),
                target_provider="spotify",
                legacy_target_id="spotify-target",
            )
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        comparisons = list(executor.map(observe, range(80)))

    snapshot = collector.snapshot()
    assert len(snapshot.comparisons) == 80
    assert {row.source_id for row in snapshot.comparisons} == {
        f"source-{index}" for index in range(80)
    }
    assert snapshot.by_route == {"ytmusic->spotify": 80}
    assert snapshot.by_disagreement == {"agreement": 80}
    assert all(row.disagreement == "agreement" for row in comparisons if row)


def test_snapshot_counts_comparisons_by_route_and_disagreement():
    target = CatalogTrack(
        provider="spotify",
        native_id="spotify-target",
        title="Golden Hour",
        artists=("North Harbor",),
    )
    collector = ShadowComparisonCollector()
    runner = ShadowMatchRunner(
        TrackMatchingEngine(
            {"spotify": InMemoryCatalogAdapter("spotify", [target])}
        ),
        collector,
    )

    async def observe_all():
        for provider, source_id, legacy_target_id in (
            ("tidal", "tidal-agreement", "spotify-target"),
            ("tidal", "tidal-disagreement", "spotify-legacy"),
            ("ytmusic", "youtube-recovery", None),
        ):
            await runner.observe(
                source_track=TrackIdentity(
                    provider=provider,
                    native_id=source_id,
                    title="Golden Hour",
                    artists=("North Harbor",),
                ),
                target_provider="spotify",
                legacy_target_id=legacy_target_id,
            )

    asyncio.run(observe_all())

    snapshot = collector.snapshot()
    assert snapshot.by_route == {"tidal->spotify": 2, "ytmusic->spotify": 1}
    assert snapshot.by_disagreement == {
        "agreement": 1,
        "candidate_disagreement": 1,
        "legacy_not_found_v2_match": 1,
    }
