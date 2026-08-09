"""Tests for the Spotify → Tidal sync service helpers."""

from types import SimpleNamespace

from spotify_to_tidal.infrastructure.cache import TrackMatchCache
from spotify_to_tidal.services.spotify_sync_service import (
    get_new_spotify_tracks,
    get_tracks_for_new_tidal_playlist,
    pick_tidal_playlist_for_spotify_playlist,
)


def _failure_cache_stub(known: set | None = None):
    known = known or set()

    class _Stub:
        def has_match_failure(self, track_id: str) -> bool:
            return track_id in known

    return _Stub()


def test_get_new_spotify_tracks_filters_known_and_failures():
    tracks = [
        {"id": "a"},
        {"id": "b"},
        {"id": "c"},
        {"id": ""},   # skipped: missing id
    ]
    cache = TrackMatchCache()
    cache.insert(("a", 100))  # already known
    failure = _failure_cache_stub({"b"})  # known failure

    result = get_new_spotify_tracks(tracks, cache, failure)
    assert [t["id"] for t in result] == ["c"]


def test_get_tracks_for_new_tidal_playlist_dedups():
    cache = TrackMatchCache()
    cache.insert(("a", 100))
    cache.insert(("b", 200))
    cache.insert(("c", 100))  # collision → dropped

    tracks = [
        {"id": "a", "name": "A", "artists": [{"name": "Ar"}]},
        {"id": "b", "name": "B", "artists": [{"name": "Br"}]},
        {"id": "c", "name": "C", "artists": [{"name": "Cr"}]},
    ]
    out = get_tracks_for_new_tidal_playlist(tracks, cache)
    assert out == [100, 200]


def test_pick_tidal_playlist_for_spotify_playlist_match():
    sp_playlist = {"name": "Existing"}
    tidal_playlists = {"Existing": SimpleNamespace(name="Existing")}
    sp, td = pick_tidal_playlist_for_spotify_playlist(sp_playlist, tidal_playlists)
    assert sp is sp_playlist
    assert td.name == "Existing"


def test_pick_tidal_playlist_for_spotify_playlist_no_match():
    sp_playlist = {"name": "New"}
    tidal_playlists = {"Other": SimpleNamespace(name="Other")}
    sp, td = pick_tidal_playlist_for_spotify_playlist(sp_playlist, tidal_playlists)
    assert sp is sp_playlist
    assert td is None
