"""Tests for the failure-cache bulk-load fast path."""

from sqlalchemy import create_engine

from spotify_to_tidal.infrastructure.cache import MatchFailureDatabase


def _fresh_db(mocker):
    engine = create_engine("sqlite:///:memory:")
    mocker.patch(
        "spotify_to_tidal.infrastructure.cache.sqlalchemy.create_engine",
        return_value=engine,
    )
    return MatchFailureDatabase()


def test_bulk_load_warms_in_memory_mirror(mocker):
    db = _fresh_db(mocker)
    db.cache_match_failure("t1")
    db.cache_match_failure("t2")
    db.cache_match_failure("t3")

    active = db.bulk_load_active()
    assert active == {"t1", "t2", "t3"}
    assert db._active_cache == {"t1", "t2", "t3"}


def test_has_match_failure_after_bulk_load_is_pure_set_lookup(mocker):
    db = _fresh_db(mocker)
    db.cache_match_failure("t1")
    db.bulk_load_active()

    # After warming, has_match_failure must NOT touch the DB.
    sentinel = object()
    mocker.patch.object(db, "engine", sentinel)  # would crash if used
    assert db.has_match_failure("t1") is True
    assert db.has_match_failure("missing") is False


def test_cache_match_failure_keeps_mirror_in_sync(mocker):
    db = _fresh_db(mocker)
    db.bulk_load_active()
    assert db._active_cache == set()
    db.cache_match_failure("new")
    assert "new" in db._active_cache


def test_remove_match_failure_keeps_mirror_in_sync(mocker):
    db = _fresh_db(mocker)
    db.cache_match_failure("t1")
    db.bulk_load_active()
    assert "t1" in db._active_cache
    db.remove_match_failure("t1")
    assert "t1" not in db._active_cache


def test_track_match_cache_insert_many():
    from spotify_to_tidal.infrastructure.cache import TrackMatchCache

    c = TrackMatchCache()
    c.insert_many([("a", 1), ("b", 2), ("c", 3)])
    assert c.get("a") == 1
    assert c.get("b") == 2
    assert c.get("c") == 3
