from __future__ import annotations

import asyncio
import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    SearchIntent,
    TrackIdentity,
    TrackMatchingEngine,
)
from spotify_to_tidal.domain.matching import MatchTelemetryCollector
from spotify_to_tidal.infrastructure.matching_cache_v2 import MatchCacheV2
from spotify_to_tidal.providers.spotify.catalog import SpotifyCatalogAdapter
from spotify_to_tidal.providers.tidal.catalog import TidalCatalogAdapter
from spotify_to_tidal.providers.ytmusic.catalog import YTMusicCatalogAdapter


class _FailIfSearchedAdapter:
    provider = "tidal"
    capabilities = CatalogCapabilities()

    async def search(self, intent: SearchIntent):
        raise AssertionError(f"unexpected catalog search: {intent.kind}")


class _SpotifySdk:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, **_kwargs):
        self.calls += 1
        return {
            "tracks": {
                "items": [
                    {
                        "id": "spotify-target",
                        "name": "Golden Hour",
                        "artists": [{"name": "North Harbor"}],
                        "duration_ms": 201_000,
                        "album": {"name": "Signals", "release_date": "2024"},
                    },
                    {
                        "id": "spotify-target",
                        "name": "Golden Hour",
                        "artists": [{"name": "North Harbor"}],
                        "duration_ms": 201_000,
                        "album": {"name": "Signals", "release_date": "2024"},
                    },
                ]
            }
        }


class _TidalSdk:
    def __init__(self) -> None:
        self.calls = 0
        self.track = SimpleNamespace(
            id="tidal-target",
            name="Golden Hour",
            artists=[SimpleNamespace(name="North Harbor")],
            duration=201,
            isrc=None,
            version=None,
            album=SimpleNamespace(name="Signals", release_date="2024"),
            track_num=1,
        )

    def get_tracks_by_isrc(self, _isrc):
        self.calls += 1
        return []

    def search(self, *_args, **_kwargs):
        self.calls += 1
        return {"tracks": [self.track]}


class _YTMusicSdk:
    def __init__(self) -> None:
        self.calls = 0

    def search(self, *_args, **_kwargs):
        self.calls += 1
        item = {
            "videoId": "youtube-target",
            "title": "Golden Hour",
            "artists": [{"name": "North Harbor"}],
            "duration_seconds": 201,
        }
        return [item, item]


def test_fresh_positive_cache_hit_reconstructs_the_decision_without_catalog_io(
    tmp_path,
):
    composed = TrackIdentity(
        provider="spotify",
        native_id="source-1",
        title="Canción del Corazón",
        artists=("María Sol",),
        duration_ms=187_000,
    )
    decomposed = TrackIdentity(
        provider="spotify",
        native_id="source-1",
        title="Cancio\u0301n del Corazo\u0301n",
        artists=("Mari\u0301a Sol",),
        duration_ms=187_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="target-1",
        title="Cancion del Corazon",
        artists=("Maria Sol",),
        duration_ms=187_000,
    )
    cache = MatchCacheV2(tmp_path / "matches.db")

    live = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [candidate])},
            cache=cache,
        ).find_match(composed, "tidal")
    )
    cached = asyncio.run(
        TrackMatchingEngine(
            {"tidal": _FailIfSearchedAdapter()},
            cache=cache,
        ).find_match(decomposed, "tidal")
    )

    assert live.matcher_version == "phase4-v1"
    assert cached == live
    assert cached.selected == candidate
    assert cached.alternatives == live.alternatives
    assert cached.evidence == live.evidence
    cache.close()


def test_incoherent_cached_positive_degrades_to_miss_instead_of_auto_matching(
    tmp_path,
):
    database = tmp_path / "matches.db"
    source = TrackIdentity(
        provider="spotify",
        native_id="source-corrupt-positive",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    original = CatalogTrack(
        provider="tidal",
        native_id="declared-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    recovered = replace(original, native_id="recovered-target")
    with MatchCacheV2(database) as cache:
        seeded = asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [original])}, cache=cache
            ).find_match(source, "tidal")
        )
        assert seeded.selected == original

    with sqlite3.connect(database) as connection:
        payload = json.loads(
            connection.execute(
                "SELECT evidence_json FROM match_cache_v2"
            ).fetchone()[0]
        )
        payload["selected"]["provider"] = "spotify"
        payload["selected"]["native_id"] = "wrong-provider"
        connection.execute(
            "UPDATE match_cache_v2 SET evidence_json = ?",
            (json.dumps(payload),),
        )

    with MatchCacheV2(database) as reopened:
        decision = asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [recovered])},
                cache=reopened,
            ).find_match(source, "tidal")
        )

    assert (decision.status, decision.selected) == ("matched", recovered)


def test_cached_candidate_with_out_of_range_score_degrades_to_miss(tmp_path):
    database = tmp_path / "matches.db"
    source = TrackIdentity(
        provider="spotify",
        native_id="source-corrupt-score",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    original = CatalogTrack(
        provider="tidal",
        native_id="declared-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    recovered = replace(original, native_id="recovered-target")
    with MatchCacheV2(database) as cache:
        asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [original])}, cache=cache
            ).find_match(source, "tidal")
        )

    with sqlite3.connect(database) as connection:
        candidates = json.loads(
            connection.execute(
                "SELECT candidates_json FROM match_cache_v2"
            ).fetchone()[0]
        )
        candidates[0]["score"] = 1.5
        connection.execute(
            "UPDATE match_cache_v2 SET candidates_json = ?",
            (json.dumps(candidates),),
        )

    with MatchCacheV2(database) as reopened:
        decision = asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [recovered])},
                cache=reopened,
            ).find_match(source, "tidal")
        )

    assert decision.selected == recovered


def test_cached_positive_with_invalid_evidence_degrades_to_miss(tmp_path):
    database = tmp_path / "matches.db"
    source = TrackIdentity(
        provider="spotify",
        native_id="source-corrupt-evidence",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    original = CatalogTrack(
        provider="tidal",
        native_id="declared-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    recovered = replace(original, native_id="recovered-target")
    with MatchCacheV2(database) as cache:
        asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [original])}, cache=cache
            ).find_match(source, "tidal")
        )

    with sqlite3.connect(database) as connection:
        payload = json.loads(
            connection.execute(
                "SELECT evidence_json FROM match_cache_v2"
            ).fetchone()[0]
        )
        payload["decision"]["title_score"] = "not-a-score"
        connection.execute(
            "UPDATE match_cache_v2 SET evidence_json = ?",
            (json.dumps(payload),),
        )

    with MatchCacheV2(database) as reopened:
        decision = asyncio.run(
            TrackMatchingEngine(
                {"tidal": InMemoryCatalogAdapter("tidal", [recovered])},
                cache=reopened,
            ).find_match(source, "tidal")
        )

    assert decision.selected == recovered


def test_fresh_ambiguous_cache_hit_reconstructs_alternatives_without_catalog_io(
    tmp_path,
):
    source = TrackIdentity(
        provider="spotify",
        native_id="source-ambiguous",
        title="Shared Signal",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    candidates = [
        CatalogTrack(
            provider="tidal",
            native_id=native_id,
            title="Shared Signal",
            artists=("North Harbor",),
            duration_ms=201_000,
        )
        for native_id in ("target-a", "target-b")
    ]
    cache = MatchCacheV2(tmp_path / "matches.db")

    live = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", candidates)}, cache=cache
        ).find_match(source, "tidal")
    )
    cached = asyncio.run(
        TrackMatchingEngine(
            {"tidal": _FailIfSearchedAdapter()}, cache=cache
        ).find_match(source, "tidal")
    )

    assert live.status == "ambiguous"
    assert cached == live
    assert [row.track.native_id for row in cached.alternatives] == [
        "target-a",
        "target-b",
    ]
    cache.close()


def test_not_found_retry_later_reconstructs_the_decision_without_catalog_io(
    tmp_path,
):
    source = TrackIdentity(
        provider="spotify",
        native_id="source-missing",
        title="Signal Fire",
        artists=("Mica Stone",),
        duration_ms=205_000,
    )
    rejected = CatalogTrack(
        provider="tidal",
        native_id="wrong-target",
        title="Different Song",
        artists=("Other Artist",),
        duration_ms=80_000,
    )
    cache = MatchCacheV2(tmp_path / "matches.db")

    live = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [rejected])}, cache=cache
        ).find_match(source, "tidal")
    )
    cached = asyncio.run(
        TrackMatchingEngine(
            {"tidal": _FailIfSearchedAdapter()}, cache=cache
        ).find_match(source, "tidal")
    )

    assert live.status == "not_found"
    assert live.strategy == "title_artist>title"
    assert cached == live
    assert cached.alternatives[0].track == rejected
    cache.close()


def test_live_spotify_search_records_one_observation_with_one_sdk_call():
    source = TrackIdentity(
        provider="tidal",
        native_id="source-telemetry",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    sdk = _SpotifySdk()
    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"spotify": SpotifyCatalogAdapter(sdk)}, telemetry=telemetry
    )

    decision = asyncio.run(engine.find_match(source, "spotify"))

    observation = telemetry.snapshot().observations[0]
    assert decision.status == "matched"
    assert sdk.calls == 1
    assert (
        len(telemetry.snapshot().observations),
        observation.sdk_calls,
        observation.unique_candidates,
        observation.stop_reason,
    ) == (1, 1, 1, "accepted")
    assert observation.latency_ms >= 0


def test_tidal_telemetry_counts_adapter_visible_sdk_calls():
    source = TrackIdentity(
        provider="spotify",
        native_id="source-tidal-telemetry",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
        isrc="ZZAAA0000001",
    )
    sdk = _TidalSdk()
    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"tidal": TidalCatalogAdapter(sdk)}, telemetry=telemetry
    )

    decision = asyncio.run(engine.find_match(source, "tidal"))

    observation = telemetry.snapshot().observations[0]
    assert decision.status == "matched"
    assert sdk.calls == 2
    assert (observation.sdk_calls, observation.unique_candidates) == (2, 1)


def test_ytmusic_telemetry_counts_the_sdk_call_and_unique_candidates():
    source = TrackIdentity(
        provider="spotify",
        native_id="source-ytmusic-telemetry",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    sdk = _YTMusicSdk()
    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"ytmusic": YTMusicCatalogAdapter(sdk)}, telemetry=telemetry
    )

    decision = asyncio.run(engine.find_match(source, "ytmusic"))

    observation = telemetry.snapshot().observations[0]
    assert decision.status == "matched"
    assert sdk.calls == 1
    assert (observation.sdk_calls, observation.unique_candidates) == (1, 1)


def test_isrc_early_stop_counts_the_whole_unique_candidate_batch():
    source = TrackIdentity(
        provider="tidal",
        native_id="source-isrc-telemetry",
        title="Golden Hour",
        artists=("North Harbor",),
        isrc="ZZAAA0000001",
    )

    class _IsrcSpotifySdk:
        def search(self, **_kwargs):
            return {
                "tracks": {
                    "items": [
                        {
                            "id": "exact-target",
                            "name": "Localized Title",
                            "artists": [{"name": "Localized Artist"}],
                            "external_ids": {"isrc": "ZZAAA0000001"},
                            "album": {},
                        },
                        {
                            "id": "other-target",
                            "name": "Other Song",
                            "artists": [{"name": "Other Artist"}],
                            "external_ids": {"isrc": "ZZBBB0000002"},
                            "album": {},
                        },
                    ]
                }
            }

    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"spotify": SpotifyCatalogAdapter(_IsrcSpotifySdk())}, telemetry=telemetry
    )

    decision = asyncio.run(engine.find_match(source, "spotify"))

    observation = telemetry.snapshot().observations[0]
    assert decision.status == "exact"
    assert (observation.sdk_calls, observation.unique_candidates) == (1, 2)
    assert observation.stop_reason == "isrc_exact"


def test_stale_positive_revalidates_and_replaces_the_cached_decision(tmp_path):
    current = [datetime(2026, 8, 14, tzinfo=timezone.utc)]
    source = TrackIdentity(
        provider="spotify",
        native_id="source-stale",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    old = CatalogTrack(
        provider="tidal",
        native_id="old-target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    refreshed = replace(old, native_id="refreshed-target")
    cache = MatchCacheV2(
        tmp_path / "matches.db",
        positive_ttl=timedelta(minutes=5),
        clock=lambda: current[0],
    )
    asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [old])}, cache=cache
        ).find_match(source, "tidal")
    )
    current[0] += timedelta(minutes=5)

    revalidated = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [refreshed])}, cache=cache
        ).find_match(source, "tidal")
    )
    cached = asyncio.run(
        TrackMatchingEngine(
            {"tidal": _FailIfSearchedAdapter()}, cache=cache
        ).find_match(source, "tidal")
    )

    assert revalidated.selected == refreshed
    assert cached == revalidated
    cache.close()


def test_unavailable_is_observed_but_never_cached(tmp_path):
    source = TrackIdentity(
        provider="spotify",
        native_id="source-unavailable",
        title="Signal Fire",
        artists=("Mica Stone",),
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="recovered-target",
        title="Signal Fire",
        artists=("Mica Stone",),
    )
    cache = MatchCacheV2(tmp_path / "matches.db")
    telemetry = MatchTelemetryCollector()

    unavailable = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [], unavailable=True)},
            cache=cache,
            telemetry=telemetry,
        ).find_match(source, "tidal")
    )
    recovered = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}, cache=cache
        ).find_match(source, "tidal")
    )

    observation = telemetry.snapshot().observations[0]
    assert unavailable.status == "unavailable"
    assert recovered.selected == candidate
    assert (observation.stop_reason, observation.sdk_calls) == (
        "catalog_unavailable",
        0,
    )
    cache.close()


def test_cache_hit_records_zero_sdk_calls_and_the_original_unique_candidate_count(
    tmp_path,
):
    source = TrackIdentity(
        provider="spotify",
        native_id="source-cache-telemetry",
        title="Shared Signal",
        artists=("North Harbor",),
    )
    candidates = [
        CatalogTrack("tidal", native_id, "Shared Signal", ("North Harbor",))
        for native_id in ("target-a", "target-b")
    ]
    cache = MatchCacheV2(tmp_path / "matches.db")
    asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", candidates)}, cache=cache
        ).find_match(source, "tidal")
    )
    telemetry = MatchTelemetryCollector()

    asyncio.run(
        TrackMatchingEngine(
            {"tidal": _FailIfSearchedAdapter()},
            cache=cache,
            telemetry=telemetry,
        ).find_match(source, "tidal")
    )

    observation = telemetry.snapshot().observations[0]
    assert (observation.sdk_calls, observation.unique_candidates) == (0, 2)
    assert observation.stop_reason == "cache_hit"
    cache.close()


def test_concurrent_calls_keep_sdk_call_counts_isolated():
    sdk = _SpotifySdk()
    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"spotify": SpotifyCatalogAdapter(sdk)}, telemetry=telemetry
    )
    source = TrackIdentity(
        provider="tidal",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )

    async def run_concurrently():
        return await asyncio.gather(
            *(
                engine.find_match(replace(source, native_id=f"source-{index}"), "spotify")
                for index in range(12)
            )
        )

    decisions = asyncio.run(run_concurrently())
    observations = telemetry.snapshot().observations

    assert all(decision.status == "matched" for decision in decisions)
    assert len(observations) == 12
    assert {observation.sdk_calls for observation in observations} == {1}
