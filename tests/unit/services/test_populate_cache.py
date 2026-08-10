"""Tests for the O(N+M) ``populate_track_match_cache`` rewrite."""

from types import SimpleNamespace

from spotify_to_tidal.infrastructure.cache import TrackMatchCache
from spotify_to_tidal.services.spotify_sync_service import (
    _index_tidal_tracks,
    populate_track_match_cache,
)


def _td_track(track_id, name, artists, isrc=None, duration=180, available=True):
    return SimpleNamespace(
        id=track_id,
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        isrc=isrc,
        duration=duration,
        version="",
        available=available,
    )


def _sp_track(track_id, name, artists, isrc=None, duration_ms=180_000, track_number=1):
    return {
        "id": track_id,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc} if isrc else {},
        "duration_ms": duration_ms,
        "track_number": track_number,
        "album": {
            "name": "Album",
            "artists": [{"name": artists[0]}] if artists else [],
        },
    }


def test_index_tidal_tracks_buckets_by_isrc_and_name_artist():
    tracks = [
        _td_track(1, "Song A", ["Artist 1"], isrc="ISRC-A"),
        _td_track(2, "Song B", ["Artist 2"], isrc="ISRC-B"),
        _td_track(3, "Song A (Remastered)", ["Artist 1"]),  # no ISRC
        _td_track(4, "Unavailable", ["Artist 3"], available=False),
    ]
    by_isrc, by_name_artist = _index_tidal_tracks(tracks)
    assert set(by_isrc) == {"ISRC-A", "ISRC-B"}
    # Unavailable track must NOT be indexed
    assert all(t.id != 4 for buckets in by_name_artist.values() for t in buckets)
    # The simple+canonicalize key for "Song A (Remastered)" collapses to "song a"
    keys = list(by_name_artist.keys())
    assert ("song a", "artist 1") in keys


def test_populate_uses_isrc_fast_path():
    spotify = [_sp_track("sp1", "Song", ["Artist"], isrc="MATCH-ISRC")]
    tidal = [_td_track(100, "Song", ["Artist"], isrc="MATCH-ISRC", duration=180)]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, tidal, cache)
    assert cache.get("sp1") == 100


def test_populate_falls_back_to_name_artist_bucket():
    # Spotify has no ISRC → ISRC fast path can't be used. The name+artist
    # bucket must still find the Tidal candidate.
    spotify = [_sp_track("sp1", "Song", ["Artist"], duration_ms=180_000)]
    tidal = [_td_track(100, "Song", ["Artist"], duration=180)]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, tidal, cache)
    assert cache.get("sp1") == 100


def test_populate_does_not_double_pair_same_tidal_track():
    """If two Spotify tracks would both match the same Tidal track, only
    the first one wins (legacy semantics)."""
    spotify = [
        _sp_track("sp1", "Song", ["Artist"], isrc="ISRC-X"),
        _sp_track("sp2", "Song", ["Artist"], isrc="ISRC-X"),
    ]
    tidal = [_td_track(100, "Song", ["Artist"], isrc="ISRC-X")]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, tidal, cache)
    assert cache.get("sp1") == 100
    assert cache.get("sp2") is None


def test_populate_skips_unavailable_tidal_tracks():
    spotify = [_sp_track("sp1", "Song", ["Artist"], isrc="ISRC-X")]
    tidal = [_td_track(100, "Song", ["Artist"], isrc="ISRC-X", available=False)]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, tidal, cache)
    assert cache.get("sp1") is None


def test_populate_ignores_spotify_tracks_without_id():
    spotify = [
        {
            "id": "",
            "name": "X",
            "artists": [{"name": "A"}],
            "external_ids": {},
            "duration_ms": 100_000,
            "track_number": 1,
            "album": {"name": "Album", "artists": [{"name": "A"}]},
        }
    ]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, [], cache)
    # No crash, no entries
    assert cache.get("") is None


def test_populate_scales_linearly():
    """5000 × 5000 — the legacy O(N×M) loop would take seconds; we
    expect this rewrite to complete in well under a second.

    We don't assert a wall-clock bound (flaky on CI), only that the
    function returns the expected pairings."""
    spotify = [
        _sp_track(f"sp{i}", f"Track {i}", ["Artist"], isrc=f"ISRC-{i}")
        for i in range(5000)
    ]
    tidal = [
        _td_track(i, f"Track {i}", ["Artist"], isrc=f"ISRC-{i}")
        for i in range(5000)
    ]
    cache = TrackMatchCache()
    populate_track_match_cache(spotify, tidal, cache)
    # Every pair should match via ISRC
    assert cache.get("sp0") == 0
    assert cache.get("sp4999") == 4999
    assert cache.get("sp2500") == 2500


def test_populate_isrc_fast_path_case_insensitive():
    """isrc_match() normalizes with .upper(); the ISRC index must match the
    same way or the fast path silently misses real-world casing differences."""
    cache = TrackMatchCache()
    # Tidal isrc en minúsculas, Spotify en mayúsculas (caso real entre plataformas)
    tidal = [_td_track(1, "Song", ["Artist"], isrc="abcde1234567")]
    spotify = [_sp_track("sp1", "Song", ["Artist"], isrc="ABCDE1234567")]

    populate_track_match_cache(spotify, tidal, cache)

    assert cache.get("sp1") == 1
