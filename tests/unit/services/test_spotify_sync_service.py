"""Tests for the Spotify → Tidal sync service helpers."""

from types import SimpleNamespace

from spotify_to_tidal.infrastructure.cache import TrackMatchCache
from spotify_to_tidal.services.spotify_sync_service import (
    get_new_spotify_tracks,
    get_tracks_for_new_tidal_playlist,
    pick_tidal_playlist_for_spotify_playlist,
    sync_favorites_wrapper,
    sync_playlists_wrapper,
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


# --- T-08: sync wrappers return stats dicts (matched/total/not_found) --------

def _make_tidal_session(mocker):
    tidal_session = mocker.Mock()
    tidal_session.user.favorites.add_track = mocker.Mock()
    return tidal_session


def _patch_favorites_pipeline(mocker, tracks, existing):
    """Mock every collaborator of ``sync_favorites`` so only the stats
    counting and the wrapper return value stay real."""

    async def _fake_fetch(*a, **k):
        return tracks

    async def _fake_favorites(*a, **k):
        return existing

    async def _fake_search(*a, **k):
        return None

    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.fetch_favorite_tracks",
        new=_fake_fetch,
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.get_all_favorites",
        new=_fake_favorites,
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.populate_track_match_cache"
    )
    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.search_new_tracks_on_tidal",
        new=_fake_search,
    )


def test_sync_favorites_wrapper_returns_stats(mocker):
    """T-08: the favorites wrapper returns {total, matched, not_found} and the
    newly matched tracks are added to Tidal favorites."""
    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    track_cache.insert(("s2", 200))
    _patch_favorites_pipeline(
        mocker,
        tracks=[{"id": "s1"}, {"id": "s2"}, {"id": "s3"}],
        existing=[],
    )
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 3, "matched": 2, "not_found": 1}
    assert tidal.user.favorites.add_track.call_count == 2


def test_sync_favorites_wrapper_counts_existing_matches(mocker):
    """T-08 triangulation: tracks already on Tidal still count as matched but
    are not added again (different code path: new_ids empty)."""
    track_cache = TrackMatchCache()
    track_cache.insert(("s1", 100))
    track_cache.insert(("s2", 200))
    _patch_favorites_pipeline(
        mocker,
        tracks=[{"id": "s1"}, {"id": "s2"}, {"id": "s3"}],
        existing=[SimpleNamespace(id=100), SimpleNamespace(id=200)],
    )
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 3, "matched": 2, "not_found": 1}
    tidal.user.favorites.add_track.assert_not_called()


def test_sync_favorites_wrapper_empty_playlist(mocker):
    """T-08 edge case: no favorite tracks → zeroed stats, no Tidal work."""
    track_cache = TrackMatchCache()
    _patch_favorites_pipeline(mocker, tracks=[], existing=[])
    tidal = _make_tidal_session(mocker)

    stats = sync_favorites_wrapper(
        mocker.Mock(),
        tidal,
        SimpleNamespace(),
        track_cache=track_cache,
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 0, "matched": 0, "not_found": 0}
    tidal.user.favorites.add_track.assert_not_called()


def test_sync_playlists_wrapper_aggregates_stats(mocker):
    """T-08: the playlists wrapper sums per-playlist stats across pairs."""
    async def _fake_sync_playlist(
        session_s, session_t, sp, td, config, track_cache, failure_cache
    ):
        if sp["name"] == "A":
            return {"total": 10, "matched": 9, "not_found": 1}
        return {"total": 5, "matched": 5, "not_found": 0}

    mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.sync_playlist",
        new=_fake_sync_playlist,
    )

    stats = sync_playlists_wrapper(
        mocker.Mock(),
        mocker.Mock(),
        [({"name": "A"}, None), ({"name": "B"}, None)],
        SimpleNamespace(),
        track_cache=TrackMatchCache(),
        failure_cache=_failure_cache_stub(),
    )

    assert stats == {"total": 15, "matched": 14, "not_found": 1}
