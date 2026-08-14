"""Behavior tests for the persistent match cache v2 seam."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from spotify_to_tidal.infrastructure.matching_cache_v2 import (
    MatchCacheRecord,
    MatchCacheV2,
    MatchKey,
    source_fingerprint,
)


def _track_payload(native_id: str) -> dict[str, object]:
    return {
        "provider": "tidal",
        "native_id": native_id,
        "title": "Blue Train",
        "artists": ["John Coltrane"],
        "featured_artists": [],
        "duration_ms": 640_000,
        "isrc": None,
        "version": None,
        "album": None,
        "track_number": None,
        "year": None,
        "metadata_quality": "high",
    }


def _evidence_payload() -> dict[str, object]:
    return {
        "title_score": 1.0,
        "artist_score": 1.0,
        "duration_score": 1.0,
        "isrc_match": None,
        "version_compatible": True,
        "evidence_families": ["title", "artist", "duration"],
        "contradictions": [],
    }


def _candidate_payload(native_id: str, score: float) -> dict[str, object]:
    return {
        "track": _track_payload(native_id),
        "score": score,
        "evidence": _evidence_payload(),
    }


def _positive_record(
    status: str = "matched", native_id: str = "tidal-42"
) -> MatchCacheRecord:
    return MatchCacheRecord(
        status=status,
        target_id=native_id,
        evidence={
            "selected": _track_payload(native_id),
            "decision": _evidence_payload(),
            "top1_score": 0.94,
            "margin": 1.0,
        },
        candidates=(_candidate_payload(native_id, 0.94),),
        strategy="title_artist",
    )


def test_source_fingerprint_is_deterministic_for_canonical_metadata():
    first = {
        "title": "Canción",
        "artists": ["Beyoncé", "Jay-Z"],
        "duration_seconds": 212,
    }
    reordered = {
        "duration_seconds": 212,
        "artists": ["Beyonce\u0301", "Jay-Z"],
        "title": "Cancio\u0301n",
    }

    assert source_fingerprint(first) == source_fingerprint(reordered)
    assert source_fingerprint(first) != source_fingerprint(
        {**first, "duration_seconds": 213}
    )


def test_positive_match_persists_between_cache_instances(tmp_path):
    database = tmp_path / "matches.db"
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    now = datetime(2026, 8, 14, tzinfo=timezone.utc)

    with MatchCacheV2(database, clock=lambda: now) as cache:
        cache.store(
            key,
            _positive_record(),
        )

    with MatchCacheV2(database, clock=lambda: now) as reopened:
        result = reopened.lookup(key)

    assert result.state == "hit"
    assert result.record is not None
    assert result.record.status == "matched"
    assert result.record.target_id == "tidal-42"
    assert result.record.evidence["selected"]["native_id"] == "tidal-42"


def test_expired_positive_is_observable_as_stale_for_revalidation(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    current = [datetime(2026, 8, 14, tzinfo=timezone.utc)]
    cache = MatchCacheV2(
        tmp_path / "matches.db",
        positive_ttl=timedelta(hours=12),
        clock=lambda: current[0],
    )
    cache.store(key, _positive_record(status="exact"))

    current[0] += timedelta(hours=12)
    result = cache.lookup(key)

    assert result.state == "stale"
    assert result.record is not None
    assert result.record.target_id == "tidal-42"
    assert result.record.validated_at == datetime(2026, 8, 14, tzinfo=timezone.utc)
    assert result.record.expires_at == current[0]
    cache.close()


def test_ambiguous_match_has_short_ttl_and_no_failure_backoff(tmp_path):
    key = MatchKey("ytmusic", "video-1", "tidal", "matcher-v2", "fingerprint-1")
    current = [datetime(2026, 8, 14, tzinfo=timezone.utc)]
    database = tmp_path / "matches.db"
    with MatchCacheV2(
        database,
        ambiguous_ttl=timedelta(minutes=20),
        clock=lambda: current[0],
    ) as cache:
        cache.store(
            key,
            MatchCacheRecord(
                status="ambiguous",
                candidates=(
                    _candidate_payload("tidal-1", 0.91),
                    _candidate_payload("tidal-2", 0.90),
                ),
                evidence={
                    "selected": None,
                    "decision": _evidence_payload(),
                    "top1_score": 0.91,
                    "margin": 0.01,
                },
            ),
        )

    with MatchCacheV2(
        database,
        ambiguous_ttl=timedelta(minutes=20),
        clock=lambda: current[0],
    ) as reopened:
        fresh = reopened.lookup(key)
        assert fresh.state == "hit"
        assert fresh.record is not None
        assert fresh.record.candidates[0]["track"]["native_id"] == "tidal-1"
        assert fresh.record.expires_at == current[0] + timedelta(minutes=20)
        assert fresh.record.next_retry is None

        current[0] += timedelta(minutes=20)
        assert reopened.lookup(key).state == "miss"


def test_not_found_backoff_grows_and_is_bounded(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    current = [datetime(2026, 8, 14, tzinfo=timezone.utc)]
    database = tmp_path / "matches.db"

    observed_delays = []
    for expected_count in range(1, 5):
        with MatchCacheV2(
            database,
            negative_base_backoff=timedelta(hours=1),
            negative_max_backoff=timedelta(hours=4),
            clock=lambda: current[0],
        ) as cache:
            cache.store(
                key,
                MatchCacheRecord(status="not_found", strategy="budget_exhausted"),
            )
            result = cache.lookup(key)
            assert result.state == "retry_later"
            assert result.record is not None
            assert result.record.failure_count == expected_count
            assert result.record.strategy == "budget_exhausted"
            observed_delays.append(result.record.next_retry - current[0])
            current[0] = result.record.next_retry

        with MatchCacheV2(database, clock=lambda: current[0]) as reopened:
            assert reopened.lookup(key).state == "miss"

    assert observed_delays == [
        timedelta(hours=1),
        timedelta(hours=2),
        timedelta(hours=4),
        timedelta(hours=4),
    ]


def test_unavailable_is_never_persisted_or_allowed_to_replace_a_match(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    cache = MatchCacheV2(tmp_path / "matches.db")

    cache.store(key, MatchCacheRecord(status="unavailable"))
    assert cache.lookup(key).state == "miss"

    cache.store(key, _positive_record())
    cache.store(key, MatchCacheRecord(status="unavailable"))

    result = cache.lookup(key)
    assert result.state == "hit"
    assert result.record is not None
    assert result.record.target_id == "tidal-42"
    cache.close()


def test_every_match_key_component_namespaces_the_decision(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    cache = MatchCacheV2(tmp_path / "matches.db")
    cache.store(key, _positive_record())

    alternatives = (
        replace(key, source_provider="ytmusic"),
        replace(key, source_id="sp-2"),
        replace(key, target_provider="ytmusic"),
        replace(key, matcher_version="matcher-v3"),
        replace(key, source_fingerprint="fingerprint-2"),
    )

    assert [cache.lookup(other).state for other in alternatives] == ["miss"] * 5
    cache.close()


def test_legacy_negative_rows_are_not_reused_as_v2_truth(tmp_path):
    database = tmp_path / "matches.db"
    with sqlite3.connect(database) as legacy:
        legacy.execute(
            """
            CREATE TABLE match_failures (
                track_id TEXT PRIMARY KEY,
                insert_time TEXT,
                next_retry TEXT,
                fail_count INTEGER NOT NULL
            )
            """
        )
        legacy.execute(
            "INSERT INTO match_failures VALUES (?, ?, ?, ?)",
            ("sp-1", "2026-08-14", "2099-01-01", 9),
        )

    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    with MatchCacheV2(database) as cache:
        assert cache.lookup(key).state == "miss"


def test_malformed_sqlite_payload_degrades_to_cache_miss(tmp_path):
    database = tmp_path / "matches.db"
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    with MatchCacheV2(database) as cache:
        cache.store(
            key,
            MatchCacheRecord(status="not_found", strategy="title_artist>title"),
        )

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE match_cache_v2 SET evidence_json = ?",
            ("{not-json",),
        )

    with MatchCacheV2(database) as reopened:
        assert reopened.lookup(key).state == "miss"


def test_unknown_sqlite_status_degrades_to_cache_miss(tmp_path):
    database = tmp_path / "matches.db"
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    with MatchCacheV2(database) as cache:
        cache.store(key, MatchCacheRecord(status="not_found"))

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE match_cache_v2 SET status = ?",
            ("auto_matched",),
        )

    with MatchCacheV2(database) as reopened:
        assert reopened.lookup(key).state == "miss"


def test_public_store_cannot_turn_an_incoherent_positive_into_a_hit(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    record = _positive_record()
    record.evidence["selected"]["provider"] = "spotify"
    cache = MatchCacheV2(tmp_path / "matches.db")

    cache.store(key, record)

    assert cache.lookup(key).state == "miss"
    cache.close()


def test_non_finite_sqlite_timestamp_degrades_to_cache_miss(tmp_path):
    database = tmp_path / "matches.db"
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    with MatchCacheV2(database) as cache:
        cache.store(key, _positive_record())

    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE match_cache_v2 SET expires_at = ?",
            (float("inf"),),
        )

    with MatchCacheV2(database) as reopened:
        assert reopened.lookup(key).state == "miss"


def test_shared_cache_serializes_concurrent_writes_without_losing_failures(tmp_path):
    key = MatchKey("spotify", "sp-1", "tidal", "matcher-v2", "fingerprint-1")
    cache = MatchCacheV2(tmp_path / "matches.db")

    def record_failures() -> None:
        for _ in range(20):
            cache.store(key, MatchCacheRecord(status="not_found"))

    with ThreadPoolExecutor(max_workers=4) as workers:
        for future in (workers.submit(record_failures) for _ in range(4)):
            future.result()

    result = cache.lookup(key)
    assert result.state == "retry_later"
    assert result.record is not None
    assert result.record.failure_count == 80
    cache.close()
