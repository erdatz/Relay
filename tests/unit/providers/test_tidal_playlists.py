"""Tests for :mod:`spotify_to_tidal.providers.tidal.playlists` (paginators).

These exercise the real ``_get_all_chunks`` fan-out logic with duck-typed
fakes — no tidalapi network calls.
"""

import asyncio

from spotify_to_tidal.providers.tidal.playlists import (
    get_all_favorites,
    get_all_playlist_tracks,
    get_all_playlists,
    get_tidal_playlists_by_name,
)


def _identity_parser(item):
    return item


class _FakeRequest:
    """Replays canned pages keyed by offset and records every call."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def map_request(self, url, params=None):
        self.calls.append((url, dict(params or {})))
        offset = (params or {}).get("offset", 0)
        return self.pages[offset]

    def map_json(self, raw, parse=None):
        parse = parse or _identity_parser
        return [parse(i) for i in raw.get("items", [])]


def _fake_session(pages):
    session = type("FakeSession", (), {})()
    session.request = _FakeRequest(pages)
    session.parse_track = _identity_parser
    return session


def _page(items, total=None, limit=100):
    return {
        "limit": limit,
        "totalNumberOfItems": total if total is not None else len(items),
        "items": items,
    }


def test_single_page_no_fanout():
    session = _fake_session({0: _page([{"id": 1}, {"id": 2}])})
    favorites = type("Favorites", (), {"base_url": "/favorites", "session": session})()

    result = asyncio.run(get_all_favorites(favorites, chunk_size=100))

    assert [t["id"] for t in result] == [1, 2]
    assert len(session.request.calls) == 1
    assert session.request.calls[0][1]["limit"] == 100


def test_multi_page_fans_out_offsets():
    items = [{"id": i} for i in range(250)]
    session = _fake_session(
        {
            0: _page(items[:100], total=250),
            100: _page(items[100:200], total=250),
            200: _page(items[200:], total=250),
        }
    )
    favorites = type("Favorites", (), {"base_url": "/favorites", "session": session})()

    result = asyncio.run(get_all_favorites(favorites, chunk_size=100))

    assert [t["id"] for t in result] == list(range(250))
    # The extra chunks are fetched in parallel (atqdm.gather + to_thread),
    # so only the set of offsets is deterministic — not the call order.
    assert sorted(c[1]["offset"] for c in session.request.calls) == [0, 100, 200]
    assert len(session.request.calls) == 3


def test_get_all_favorites_passes_order_params():
    session = _fake_session({0: _page([{"id": 1}])})
    favorites = type("Favorites", (), {"base_url": "/fav", "session": session})()

    asyncio.run(get_all_favorites(favorites, order="DATE", order_direction="DESC", chunk_size=50))

    params = session.request.calls[0][1]
    assert params["order"] == "DATE"
    assert params["orderDirection"] == "DESC"
    assert params["limit"] == 50


def test_get_all_playlists_uses_user_endpoint_and_factory():
    session = _fake_session({0: _page(["pl1"])})
    user = type("User", (), {"id": "u42", "session": session})()
    user.playlist = type("PlaylistRef", (), {})()
    # Instance attribute: a function stored in the class dict would be bound
    # (method) when accessed via the instance and called with 2 arguments.
    user.playlist.parse_factory = _identity_parser

    result = asyncio.run(get_all_playlists(user, chunk_size=10))

    assert result == ["pl1"]
    url = session.request.calls[0][0]
    assert url == "users/u42/playlists"
    assert session.request.calls[0][1]["limit"] == 10


def test_get_all_playlist_tracks_uses_base_url():
    session = _fake_session({0: _page([{"id": 7}])})
    playlist = type("Playlist", (), {})()
    playlist._base_url = "https://fake/playlists/%s"
    playlist.id = "p9"
    playlist.session = session
    playlist.name = "Chill"

    result = asyncio.run(get_all_playlist_tracks(playlist, chunk_size=20))

    assert [t["id"] for t in result] == [7]
    assert session.request.calls[0][0] == "https://fake/playlists/p9/tracks"


def test_get_tidal_playlists_by_name_builds_mapping():
    session = _fake_session({0: _page(["A", "B"])})
    user = type("User", (), {"id": "u1", "session": session})()
    user.playlist = type("PlaylistRef", (), {})()
    user.playlist.parse_factory = lambda name: type("PL", (), {"name": name})()
    session.user = user

    mapping = get_tidal_playlists_by_name(session)

    assert set(mapping.keys()) == {"A", "B"}
