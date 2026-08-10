"""Tests for :mod:`spotify_to_tidal.infrastructure.cache`."""

import datetime

from sqlalchemy import create_engine, select

from spotify_to_tidal.infrastructure.cache import (
    MatchFailureDatabase,
    TrackMatchCache,
    get_default_caches,
)


def _patched_db(mocker):
    """Build a MatchFailureDatabase backed by an in-memory SQLite engine."""
    engine = create_engine("sqlite:///:memory:")
    mocker.patch(
        "spotify_to_tidal.infrastructure.cache.sqlalchemy.create_engine",
        return_value=engine,
    )
    return MatchFailureDatabase()


def test_cache_match_failure_records_track(mocker):
    db = _patched_db(mocker)
    db.cache_match_failure("track-1")

    with db.engine.connect() as conn:
        row = conn.execute(
            select(db.match_failures).where(db.match_failures.c.track_id == "track-1")
        ).fetchone()
    assert row is not None
    assert row.track_id == "track-1"


def test_has_match_failure_true_then_false(mocker):
    db = _patched_db(mocker)
    db.cache_match_failure("track-1")
    assert db.has_match_failure("track-1") is True
    assert db.has_match_failure("missing") is False


def test_remove_match_failure(mocker):
    db = _patched_db(mocker)
    db.cache_match_failure("track-1")
    db.remove_match_failure("track-1")
    assert db.has_match_failure("track-1") is False


def test_track_match_cache_insert_and_get():
    cache = TrackMatchCache()
    cache.insert(("sp1", 1234))
    assert cache.get("sp1") == 1234
    assert cache.get("missing") is None


def test_track_match_cache_clear():
    cache = TrackMatchCache()
    cache.insert(("sp1", 1234))
    cache.clear()
    assert cache.get("sp1") is None


def test_track_match_cache_contains():
    cache = TrackMatchCache()
    assert "sp1" not in cache
    cache.insert(("sp1", 1234))
    assert "sp1" in cache


def test_get_default_caches_is_singleton():
    fc1, mc1 = get_default_caches()
    fc2, mc2 = get_default_caches()
    assert fc1 is fc2
    assert mc1 is mc2


def test_backoff_is_capped_and_grows_with_failures(tmp_path):
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    db = MatchFailureDatabase(str(tmp_path / "c.db"))
    db.cache_match_failure("t1")
    row = db._get_next_retry_time(10)
    assert (row - datetime.datetime.now()) <= datetime.timedelta(days=7)
    # first failure is 1h, second 2h
    assert abs((db._get_next_retry_time(1) - datetime.datetime.now()) - datetime.timedelta(hours=1)) < datetime.timedelta(seconds=5)
    assert abs((db._get_next_retry_time(2) - datetime.datetime.now()) - datetime.timedelta(hours=2)) < datetime.timedelta(seconds=5)


def test_cache_match_failure_increments_fail_count(tmp_path):
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    db = MatchFailureDatabase(str(tmp_path / "c.db"))
    db.cache_match_failure("t1")
    db.cache_match_failure("t1")
    db.cache_match_failure("t1")
    with db.engine.connect() as conn:
        import sqlalchemy as sa
        row = conn.execute(sa.select(db.match_failures.c.fail_count).where(db.match_failures.c.track_id == "t1")).scalar()
    assert row == 3


def test_cache_match_failure_concurrent_no_integrity_error(tmp_path):
    """Concurrent upserts must not raise duplicate-PK IntegrityError."""
    import threading
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    db = MatchFailureDatabase(str(tmp_path / "c.db"))
    errors = []

    def _write():
        try:
            for _ in range(20):
                db.cache_match_failure("same-id")
        except Exception as e:  # noqa: BLE001
            errors.append(e)

    threads = [threading.Thread(target=_write) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_backoff_does_not_overflow_on_huge_fail_count(tmp_path):
    """2 ** (fail_count-1) hours must be capped BEFORE building the timedelta
    (fail_count >= 36 used to raise OverflowError)."""
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    db = MatchFailureDatabase(str(tmp_path / "c.db"))
    when = db._get_next_retry_time(50)
    assert (when - datetime.datetime.now()) <= datetime.timedelta(days=7)


def test_bulk_load_prunes_expired_rows(tmp_path):
    """Expired failure rows are dead weight; bulk_load_active must prune them."""
    import sqlalchemy as sa
    from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase

    db = MatchFailureDatabase(str(tmp_path / "c.db"))
    db.cache_match_failure("t1")
    with db.engine.begin() as conn:
        conn.execute(
            sa.update(db.match_failures).values(
                next_retry=datetime.datetime.now() - datetime.timedelta(days=1)
            )
        )

    db.bulk_load_active()

    assert db.has_match_failure("t1") is False
    with db.engine.connect() as conn:
        n = conn.execute(
            sa.select(sa.func.count()).select_from(db.match_failures)
        ).scalar()
    assert n == 0
