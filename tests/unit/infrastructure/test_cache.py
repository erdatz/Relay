"""Tests for :mod:`spotify_to_tidal.infrastructure.cache`."""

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
