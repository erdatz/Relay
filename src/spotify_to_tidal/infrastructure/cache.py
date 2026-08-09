"""Persistent and in-memory match caches.

Unlike the legacy ``cache.py`` module, these classes are NOT created
as module-level singletons. Callers (services / scripts / tests) build
their own instances and pass them around. A convenience
:func:`get_default_caches` factory is provided so the CLI can keep
the previous "single global cache per process" behaviour without leaking
that as a hard dependency.

Performance notes
-----------------
* :class:`MatchFailureDatabase` opens **one** SQLite connection per
  process (held by SQLAlchemy's pool) and exposes
  :meth:`bulk_load_active` so the caller can pre-fetch every still-valid
  failure in a single SELECT instead of one-row-per-track. This shaves
  hundreds of round-trips when syncing 5k+ track playlists.
* :class:`TrackMatchCache` reads are lock-free (`dict.get` is atomic in
  CPython); only writes take the lock. The cache is otherwise just a
  thin wrapper around a dict.
"""

from __future__ import annotations

import datetime
import threading
from typing import Dict, Iterable, Set

import sqlalchemy
from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    delete,
    insert,
    select,
    update,
)

__all__ = [
    "MatchFailureDatabase",
    "TrackMatchCache",
    "get_default_caches",
]


class MatchFailureDatabase:
    """SQLite database of match failures that persists between runs."""

    def __init__(self, filename: str = ".cache.db") -> None:
        self.engine = sqlalchemy.create_engine(f"sqlite:///{filename}")
        meta = MetaData()
        self.match_failures = Table(
            "match_failures",
            meta,
            Column("track_id", String, primary_key=True),
            Column("insert_time", DateTime),
            Column("next_retry", DateTime),
            sqlite_autoincrement=False,
        )
        meta.create_all(self.engine)
        # In-memory mirror of the active failures, populated lazily by the
        # first call to ``has_match_failure`` or eagerly via ``bulk_load_active``.
        # Once warm, ``has_match_failure`` is O(1) hash lookup.
        self._active_cache: set[str] | None = None
        self._cache_lock = threading.Lock()

    def _get_next_retry_time(
        self, insert_time: datetime.datetime | None = None
    ) -> datetime.datetime:
        if insert_time:
            interval = 2 * (datetime.datetime.now() - insert_time)
        else:
            interval = datetime.timedelta(days=7)
        return datetime.datetime.now() + interval

    # ---------------------------------------------------------- bulk path
    def bulk_load_active(self) -> set[str]:
        """Preload every track_id whose ``next_retry`` is still in the future.

        Returns the loaded set (so the caller can also build its own
        in-memory data structures from it). Subsequent
        :meth:`has_match_failure` calls hit the in-memory mirror.
        """
        now = datetime.datetime.now()
        stmt = select(self.match_failures.c.track_id).where(
            self.match_failures.c.next_retry >= now
        )
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).fetchall()
        active = {row.track_id for row in rows}
        with self._cache_lock:
            self._active_cache = active
        return active

    # ---------------------------------------------------------- writes
    def cache_match_failure(self, track_id: str) -> None:
        fetch_statement = select(self.match_failures).where(
            self.match_failures.c.track_id == track_id
        )
        with self.engine.connect() as connection:
            with connection.begin():
                existing = connection.execute(fetch_statement).fetchone()
                if existing:
                    connection.execute(
                        update(self.match_failures)
                        .where(self.match_failures.c.track_id == track_id)
                        .values(next_retry=self._get_next_retry_time())
                    )
                else:
                    connection.execute(
                        insert(self.match_failures),
                        {
                            "track_id": track_id,
                            "insert_time": datetime.datetime.now(),
                            "next_retry": self._get_next_retry_time(),
                        },
                    )
        # Keep the in-memory mirror in sync (if it exists)
        with self._cache_lock:
            if self._active_cache is not None:
                self._active_cache.add(track_id)

    def remove_match_failure(self, track_id: str) -> None:
        statement = delete(self.match_failures).where(
            self.match_failures.c.track_id == track_id
        )
        with self.engine.connect() as connection:
            with connection.begin():
                connection.execute(statement)
        with self._cache_lock:
            if self._active_cache is not None:
                self._active_cache.discard(track_id)

    # ---------------------------------------------------------- reads
    def has_match_failure(self, track_id: str) -> bool:
        """Return True if ``track_id`` is in the "do not retry yet" set.

        Hot path: hits the in-memory mirror once it has been loaded by
        :meth:`bulk_load_active` (recommended before any large sync).
        Cold path: per-row SELECT (kept for the standalone one-off script).
        """
        # Fast path — in-memory mirror is warm
        active = self._active_cache  # snapshot for thread safety (no lock)
        if active is not None:
            return track_id in active

        statement = select(self.match_failures.c.next_retry).where(
            self.match_failures.c.track_id == track_id
        )
        with self.engine.connect() as connection:
            row = connection.execute(statement).fetchone()
            if row:
                return row.next_retry >= datetime.datetime.now()
            return False


class TrackMatchCache:
    """In-memory mapping ``spotify_id → tidal_id``.

    Single-process: must not be shared between worker processes. Reads
    are lock-free (``dict.get`` is atomic in CPython); only writes lock.
    """

    def __init__(self) -> None:
        self._data: Dict[str, int] = {}
        self._lock = threading.Lock()

    def get(self, track_id: str) -> int | None:
        # Lock-free read: dict.get is atomic in CPython
        return self._data.get(track_id)

    def insert(self, mapping: tuple[str, int]) -> None:
        track_id, tidal_id = mapping
        with self._lock:
            self._data[track_id] = tidal_id

    def insert_many(self, mappings: Iterable[tuple[str, int]]) -> None:
        """Bulk-insert in a single lock acquisition."""
        with self._lock:
            for track_id, tidal_id in mappings:
                self._data[track_id] = tidal_id

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def __contains__(self, track_id: str) -> bool:
        return track_id in self._data


# ---------------------------------------------------------------------------
# Default-instance factory (lazy)
# ---------------------------------------------------------------------------
_failure_cache: MatchFailureDatabase | None = None
_match_cache: TrackMatchCache | None = None


def get_default_caches() -> tuple[MatchFailureDatabase, TrackMatchCache]:
    """Return the process-wide default caches, creating them on first call.

    The CLI / scripts all share these so they behave like the
    legacy module-level singletons. Tests should NOT use them — build
    fresh instances instead.
    """
    global _failure_cache, _match_cache
    if _failure_cache is None:
        _failure_cache = MatchFailureDatabase()
    if _match_cache is None:
        _match_cache = TrackMatchCache()
    return _failure_cache, _match_cache
