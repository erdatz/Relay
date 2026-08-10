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
    Integer,
    MetaData,
    String,
    Table,
    delete,
    select,
)

__all__ = [
    "MatchFailureDatabase",
    "TrackMatchCache",
    "get_default_caches",
]


class MatchFailureDatabase:
    """SQLite database of match failures that persists between runs."""

    def __init__(self, filename: str = ".cache.db") -> None:
        self.engine = sqlalchemy.create_engine(
            f"sqlite:///{filename}", connect_args={"timeout": 30}
        )
        meta = MetaData()
        self.match_failures = Table(
            "match_failures",
            meta,
            Column("track_id", String, primary_key=True),
            Column("insert_time", DateTime),
            Column("next_retry", DateTime),
            Column("fail_count", Integer, nullable=False, server_default="0"),
            sqlite_autoincrement=False,
        )
        meta.create_all(self.engine)
        # Defensive migration for databases created before fail_count
        # existed (SQLite ALTER TABLE ADD COLUMN is idempotent-guarded
        # by the try/except).
        try:
            with self.engine.begin() as conn:
                conn.execute(
                    sqlalchemy.text(
                        "ALTER TABLE match_failures "
                        "ADD COLUMN fail_count INTEGER NOT NULL DEFAULT 0"
                    )
                )
        except sqlalchemy.exc.OperationalError:
            pass
        # In-memory mirror of the active failures, populated lazily by the
        # first call to ``has_match_failure`` or eagerly via ``bulk_load_active``.
        # Once warm, ``has_match_failure`` is O(1) hash lookup.
        self._active_cache: set[str] | None = None
        self._cache_lock = threading.Lock()

    _MAX_BACKOFF = datetime.timedelta(days=7)

    def _get_next_retry_time(self, fail_count: int = 1) -> datetime.datetime:
        """Backoff grows with consecutive failures, capped at 7 days.

        ``fail_count`` is the number of consecutive failures so far
        (1 = first failure). Interval = 2 ** (fail_count - 1) hours,
        capped at ``_MAX_BACKOFF`` — a track that keeps failing is never
        blacklisted forever (the legacy code doubled from the original
        insert_time, pushing retries months/years out).
        """
        # Cap del exponente ANTES de construir el timedelta: con
        # fail_count >= 36, 2 ** (fail_count-1) horas desborda el rango
        # de datetime.timedelta y crashea en cache_match_failure.
        hours = 2 ** min(max(fail_count - 1, 0), 17)  # ~15 anios >> 7 dias
        interval = min(self._MAX_BACKOFF, datetime.timedelta(hours=hours))
        return datetime.datetime.now() + interval

    # ---------------------------------------------------------- bulk path
    def bulk_load_active(self) -> set[str]:
        """Preload every track_id whose ``next_retry`` is still in the future.

        Returns the loaded set (so the caller can also build its own
        in-memory data structures from it). Subsequent
        :meth:`has_match_failure` calls hit the in-memory mirror.
        """
        now = datetime.datetime.now()
        # Prune: las filas expiradas ya no sirven (has_match_failure
        # devuelve False) y crecerian sin limite de corrida en corrida.
        with self.engine.begin() as conn:
            conn.execute(
                delete(self.match_failures).where(
                    self.match_failures.c.next_retry < now
                )
            )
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
        from sqlalchemy.dialects.sqlite import insert as sqlite_insert

        now = datetime.datetime.now()
        with self.engine.connect() as connection:
            with connection.begin():
                existing = connection.execute(
                    select(self.match_failures.c.fail_count).where(
                        self.match_failures.c.track_id == track_id
                    )
                ).scalar()
                fail_count = 1 if existing is None else int(existing) + 1
                statement = sqlite_insert(self.match_failures).values(
                    track_id=track_id,
                    insert_time=now,
                    next_retry=self._get_next_retry_time(fail_count),
                    fail_count=fail_count,
                )
                statement = statement.on_conflict_do_update(
                    index_elements=[self.match_failures.c.track_id],
                    set_={
                        "insert_time": now,
                        "next_retry": self._get_next_retry_time(fail_count),
                        "fail_count": fail_count,
                    },
                )
                connection.execute(statement)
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
