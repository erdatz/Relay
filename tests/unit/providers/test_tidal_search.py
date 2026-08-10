"""Tests for :mod:`spotify_to_tidal.providers.tidal.search`."""

import asyncio

from spotify_to_tidal.providers.tidal.search import tidal_search


class _FakeAlbum:
    """Duck-typed ``tidalapi.Album``.

    ``refresh_num_tracks`` simulates the metadata-refresh race where
    fetching the album items corrects ``num_tracks`` to the real (lower)
    count — the situation the old code turned into a fatal
    ``RuntimeError``.
    """

    def __init__(self, album_id, num_tracks, tracks, refresh_num_tracks=False):
        self.id = album_id
        self.name = "Fake Album"
        self.num_tracks = num_tracks
        self._tracks = tracks
        self._refresh_num_tracks = refresh_num_tracks
        # ``artist_match`` expects a ``.artists`` list on any Tidal object.
        self.artists = [type("A", (), {"name": "Artist"})()]

    def tracks(self):
        if self._refresh_num_tracks:
            self.num_tracks = len(self._tracks)
        return self._tracks


class _FakeTrack:
    def __init__(self, track_id, name, duration, artists=None):
        self.id = track_id
        self.name = name
        self.duration = duration
        self.artists = artists or [type("A", (), {"name": "Artist"})()]


class _FakeSession:
    def __init__(self, albums):
        self._albums = albums

    def search(self, query, models=None, limit=None):
        return {"albums": self._albums, "tracks": []}


class _FakeLimiter:
    async def acquire(self):
        return None


def _spotify_track(track_number):
    return {
        "id": "sp1",
        "name": "Song",
        "artists": [{"name": "Artist"}],
        "album": {"name": "Fake Album", "artists": [{"name": "Artist"}]},
        "track_number": track_number,
        "duration_ms": 180000,
        "external_ids": {},
    }


def test_inconsistent_album_is_skipped_not_fatal():
    """An album whose track count lies must not abort the whole sync."""
    # Claims 6 tracks but tracks() only returns 5 while Spotify wants
    # track #6 → the album must be skipped, not crash the search.
    inconsistent = _FakeAlbum(
        "a1", num_tracks=6,
        tracks=[_FakeTrack(i, f"T{i}", 180) for i in range(5)],
    )
    session = _FakeSession([inconsistent])

    result = asyncio.run(
        tidal_search(_spotify_track(6), _FakeLimiter(), session, failure_cache=None)
    )
    assert result is None  # skipped → not found, but NO exception


def test_metadata_refresh_inconsistency_warns_and_skips():
    """When tracks() refreshes num_tracks below track_number: warn + skip."""
    # Guard sees num_tracks=6 (>= track_number), then tracks() corrects
    # num_tracks to the real 5 → previously raised RuntimeError, now logs
    # a warning and moves on to the next album.
    inconsistent = _FakeAlbum(
        "a1", num_tracks=6,
        tracks=[_FakeTrack(i, f"T{i}", 180) for i in range(5)],
        refresh_num_tracks=True,
    )
    session = _FakeSession([inconsistent])

    result = asyncio.run(
        tidal_search(_spotify_track(6), _FakeLimiter(), session, failure_cache=None)
    )
    assert result is None  # skipped → not found, but NO exception
