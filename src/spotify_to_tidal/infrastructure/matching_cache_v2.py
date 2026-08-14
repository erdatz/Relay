"""Persistent, namespaced cache for v2 matching decisions.

Legacy compatibility is intentionally conservative.  The old SQLite schema
contains only negative rows keyed by an unqualified source id, while legacy
positive matches lived only in process memory.  Consequently there is no
persisted positive record that can be migrated safely, and legacy negatives
are never treated as v2 truth.
"""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from os import PathLike
from typing import Any, Callable, Literal


CacheStatus = Literal["exact", "matched", "not_found", "ambiguous", "unavailable"]
LookupState = Literal["hit", "stale", "retry_later", "miss"]


@dataclass(frozen=True)
class MatchKey:
    source_provider: str
    source_id: str
    target_provider: str
    matcher_version: str
    source_fingerprint: str


@dataclass(frozen=True)
class MatchCacheRecord:
    status: CacheStatus
    target_id: str | None = None
    evidence: Mapping[str, Any] = field(default_factory=dict)
    candidates: tuple[Mapping[str, Any], ...] = ()
    validated_at: datetime | None = None
    expires_at: datetime | None = None
    next_retry: datetime | None = None
    strategy: str | None = None
    failure_count: int = 0


@dataclass(frozen=True)
class CacheLookup:
    state: LookupState
    record: MatchCacheRecord | None = None


def _canonicalize(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, Mapping):
        return {
            unicodedata.normalize("NFC", str(key)): _canonicalize(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonicalize(item) for item in value]
    return value


def source_fingerprint(metadata: Mapping[str, Any]) -> str:
    """Return a stable SHA-256 fingerprint for canonical source metadata."""

    payload = json.dumps(
        _canonicalize(metadata),
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


class MatchCacheV2:
    """SQLite-backed cache keyed by route, matcher version and source metadata.

    A shared instance serializes its connection with an ``RLock`` so callers
    may safely use the seam from worker threads.
    """

    def __init__(
        self,
        filename: str | PathLike[str],
        *,
        positive_ttl: timedelta = timedelta(days=30),
        ambiguous_ttl: timedelta = timedelta(hours=1),
        negative_base_backoff: timedelta = timedelta(hours=1),
        negative_max_backoff: timedelta = timedelta(days=7),
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._positive_ttl = positive_ttl
        self._ambiguous_ttl = ambiguous_ttl
        self._negative_base_backoff = negative_base_backoff
        self._negative_max_backoff = negative_max_backoff
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            str(filename), timeout=30, check_same_thread=False
        )
        self._connection.row_factory = sqlite3.Row
        with self._connection:
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS match_cache_v2 (
                    source_provider TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    target_provider TEXT NOT NULL,
                    matcher_version TEXT NOT NULL,
                    source_fingerprint TEXT NOT NULL,
                    status TEXT NOT NULL,
                    target_id TEXT,
                    evidence_json TEXT NOT NULL,
                    candidates_json TEXT NOT NULL,
                    validated_at REAL,
                    expires_at REAL,
                    next_retry REAL,
                    strategy TEXT,
                    failure_count INTEGER NOT NULL,
                    PRIMARY KEY (
                        source_provider,
                        source_id,
                        target_provider,
                        matcher_version,
                        source_fingerprint
                    )
                )
                """
            )

    def __enter__(self) -> "MatchCacheV2":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    def store(self, key: MatchKey, record: MatchCacheRecord) -> None:
        if record.status == "unavailable":
            return
        if record.status not in ("exact", "matched", "ambiguous", "not_found"):
            raise ValueError(f"unsupported cache status: {record.status}")
        if record.status in ("exact", "matched") and not record.target_id:
            raise ValueError("positive cache records require target_id")

        now = self._clock()
        positive = record.status in ("exact", "matched")
        ambiguous = record.status == "ambiguous"
        expires_at = (
            now + self._positive_ttl
            if positive
            else now + self._ambiguous_ttl if ambiguous else None
        )
        with self._lock:
            existing = self._connection.execute(
                """
                SELECT status, failure_count FROM match_cache_v2
                WHERE source_provider = ? AND source_id = ?
                    AND target_provider = ? AND matcher_version = ?
                    AND source_fingerprint = ?
                """,
                (
                    key.source_provider,
                    key.source_id,
                    key.target_provider,
                    key.matcher_version,
                    key.source_fingerprint,
                ),
            ).fetchone()
            failure_count = (
                int(existing["failure_count"]) + 1
                if record.status == "not_found"
                and existing is not None
                and existing["status"] == "not_found"
                else 1 if record.status == "not_found" else 0
            )
            backoff_seconds = min(
                self._negative_max_backoff.total_seconds(),
                self._negative_base_backoff.total_seconds()
                * (2 ** min(max(failure_count - 1, 0), 62)),
            )
            next_retry = (
                now + timedelta(seconds=backoff_seconds)
                if record.status == "not_found"
                else None
            )
            values = (
                key.source_provider,
                key.source_id,
                key.target_provider,
                key.matcher_version,
                key.source_fingerprint,
                record.status,
                record.target_id,
                json.dumps(record.evidence, ensure_ascii=False, sort_keys=True),
                json.dumps(record.candidates, ensure_ascii=False, sort_keys=True),
                now.timestamp() if positive else None,
                expires_at.timestamp() if expires_at is not None else None,
                next_retry.timestamp() if next_retry is not None else None,
                record.strategy,
                failure_count,
            )
            with self._connection:
                self._connection.execute(
                    """
                    INSERT INTO match_cache_v2 (
                        source_provider, source_id, target_provider, matcher_version,
                        source_fingerprint, status, target_id, evidence_json,
                        candidates_json, validated_at, expires_at, next_retry,
                        strategy, failure_count
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (
                        source_provider, source_id, target_provider, matcher_version,
                        source_fingerprint
                    ) DO UPDATE SET
                        status = excluded.status,
                        target_id = excluded.target_id,
                        evidence_json = excluded.evidence_json,
                        candidates_json = excluded.candidates_json,
                        validated_at = excluded.validated_at,
                        expires_at = excluded.expires_at,
                        next_retry = excluded.next_retry,
                        strategy = excluded.strategy,
                        failure_count = excluded.failure_count
                    """,
                    values,
                )

    def lookup(self, key: MatchKey) -> CacheLookup:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT status, target_id, evidence_json, candidates_json,
                    validated_at, expires_at, next_retry, strategy, failure_count
                FROM match_cache_v2
                WHERE source_provider = ? AND source_id = ?
                    AND target_provider = ? AND matcher_version = ?
                    AND source_fingerprint = ?
                """,
                (
                    key.source_provider,
                    key.source_id,
                    key.target_provider,
                    key.matcher_version,
                    key.source_fingerprint,
                ),
            ).fetchone()
            if row is None:
                return CacheLookup("miss")

            status = row["status"]
            if status not in ("exact", "matched", "ambiguous", "not_found"):
                return CacheLookup("miss")
            now_timestamp = self._clock().timestamp()
            next_retry = row["next_retry"]
            expires_at = row["expires_at"]
            if status == "not_found":
                if not _valid_timestamp(next_retry):
                    return CacheLookup("miss")
                if now_timestamp >= next_retry:
                    return CacheLookup("miss")
                state: LookupState = "retry_later"
            else:
                if not _valid_timestamp(expires_at):
                    return CacheLookup("miss")
                expired = now_timestamp >= expires_at
                if status == "ambiguous" and expired:
                    with self._connection:
                        self._connection.execute(
                            """
                            DELETE FROM match_cache_v2
                            WHERE source_provider = ? AND source_id = ?
                                AND target_provider = ? AND matcher_version = ?
                                AND source_fingerprint = ?
                            """,
                            (
                                key.source_provider,
                                key.source_id,
                                key.target_provider,
                                key.matcher_version,
                                key.source_fingerprint,
                            ),
                        )
                    return CacheLookup("miss")
                state = "stale" if expired else "hit"

            try:
                evidence = json.loads(row["evidence_json"])
                candidates = json.loads(row["candidates_json"])
            except (json.JSONDecodeError, TypeError):
                return CacheLookup("miss")
            if not isinstance(evidence, dict) or not isinstance(candidates, list):
                return CacheLookup("miss")
            unique_candidates = evidence.get("unique_candidates")
            if unique_candidates is not None and not (
                isinstance(unique_candidates, int)
                and not isinstance(unique_candidates, bool)
                and unique_candidates >= 0
            ):
                return CacheLookup("miss")
            if not all(
                _valid_cached_candidate(candidate, key.target_provider)
                for candidate in candidates
            ):
                return CacheLookup("miss")
            if status in ("exact", "matched"):
                selected = evidence.get("selected")
                if (
                    not isinstance(row["target_id"], str)
                    or not row["target_id"]
                    or not _valid_cached_track(selected, key.target_provider)
                    or selected.get("native_id") != row["target_id"]
                    or not _valid_cached_evidence(evidence.get("decision"))
                ):
                    return CacheLookup("miss")
            elif row["target_id"] is not None or evidence.get("selected") is not None:
                return CacheLookup("miss")
            if status == "ambiguous" and not _valid_cached_evidence(
                evidence.get("decision")
            ):
                return CacheLookup("miss")
            if status in ("exact", "matched", "ambiguous") and not (
                _valid_score(evidence.get("top1_score"))
                and _valid_score(evidence.get("margin"))
            ):
                return CacheLookup("miss")

            validated_at = row["validated_at"]
            if validated_at is not None and not _valid_timestamp(validated_at):
                return CacheLookup("miss")
            failure_count = row["failure_count"]
            if (
                not isinstance(failure_count, int)
                or isinstance(failure_count, bool)
                or failure_count < 0
            ):
                return CacheLookup("miss")
            if row["strategy"] is not None and not isinstance(row["strategy"], str):
                return CacheLookup("miss")

            try:
                return CacheLookup(
                    state,
                    MatchCacheRecord(
                        status=row["status"],
                        target_id=row["target_id"],
                        evidence=evidence,
                        candidates=tuple(candidates),
                        validated_at=(
                            datetime.fromtimestamp(validated_at, tz=timezone.utc)
                            if validated_at is not None
                            else None
                        ),
                        expires_at=(
                            datetime.fromtimestamp(expires_at, tz=timezone.utc)
                            if status != "not_found"
                            else None
                        ),
                        next_retry=(
                            datetime.fromtimestamp(next_retry, tz=timezone.utc)
                            if status == "not_found"
                            else None
                        ),
                        strategy=row["strategy"],
                        failure_count=failure_count,
                    ),
                )
            except (OSError, OverflowError, ValueError):
                return CacheLookup("miss")


def _valid_cached_candidate(candidate: object, target_provider: str) -> bool:
    if not isinstance(candidate, Mapping):
        return False
    score = candidate.get("score")
    track = candidate.get("track")
    return (
        _valid_score(score)
        and _valid_cached_track(track, target_provider)
        and _valid_cached_evidence(candidate.get("evidence"))
    )


def _valid_cached_track(track: object, target_provider: str) -> bool:
    if not isinstance(track, Mapping):
        return False
    artists = track.get("artists")
    featured_artists = track.get("featured_artists", [])
    optional_strings = ("isrc", "version", "album")
    optional_integers = ("duration_ms", "track_number", "year")
    return (
        track.get("provider") == target_provider
        and isinstance(track.get("native_id"), str)
        and bool(track.get("native_id"))
        and isinstance(track.get("title"), str)
        and isinstance(artists, list)
        and all(isinstance(artist, str) for artist in artists)
        and isinstance(featured_artists, list)
        and all(isinstance(artist, str) for artist in featured_artists)
        and all(
            track.get(field) is None or isinstance(track.get(field), str)
            for field in optional_strings
        )
        and all(
            track.get(field) is None
            or (
                isinstance(track.get(field), int)
                and not isinstance(track.get(field), bool)
            )
            for field in optional_integers
        )
        and track.get("metadata_quality", "standard")
        in ("high", "standard", "low")
    )


def _valid_cached_evidence(evidence: object) -> bool:
    if not isinstance(evidence, Mapping):
        return False
    artist_score = evidence.get("artist_score")
    duration_score = evidence.get("duration_score")
    isrc_match = evidence.get("isrc_match")
    families = evidence.get("evidence_families")
    contradictions = evidence.get("contradictions")
    return (
        _valid_score(evidence.get("title_score"))
        and (artist_score is None or _valid_score(artist_score))
        and (duration_score is None or _valid_score(duration_score))
        and (isrc_match is None or isinstance(isrc_match, bool))
        and isinstance(evidence.get("version_compatible"), bool)
        and isinstance(families, list)
        and all(
            family in ("isrc", "title", "artist", "duration", "version")
            for family in families
        )
        and isinstance(contradictions, list)
        and all(
            contradiction in ("isrc", "version", "duration")
            for contradiction in contradictions
        )
    )


def _valid_score(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def _valid_timestamp(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )
