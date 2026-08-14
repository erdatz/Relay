"""Tests for the ``spotify_to_tidal_reimport`` recovery script.

Covers the reimport contract the desktop app relies on:

* SUMMARY emission (design D2 / REQ-004) with total/matched/not_found
* rate-limited search using the config's ``max_concurrency``/``rate_limit``
  (the legacy ``NullRateLimiter`` is gone)
* destination playlist creation when the target name does not exist yet
  (previously the script gave up with a candidates list)
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

import pytest

from spotify_to_tidal.scripts.reimport_not_found import (
    DEFAULT_PLAYLIST_NAMES,
    _load_track_ids,
    _async_main,
)


# ---------------------------------------------------------------------------
# _load_track_ids
# ---------------------------------------------------------------------------

def test_load_track_ids_parses_spotify_ids_and_dedups(tmp_path: Path) -> None:
    f = tmp_path / "songs not found.txt"
    f.write_text(
        "= Playlist: Test Playlist =\n"
        "1234567890123456789012: Artist A - Song A\n"
        "abcdefghijklmnopqrstuv: Artist B - Song B\n"
        "1234567890123456789012: Artist A - Song A (dup)\n"
        "not-an-id: Artist C - Song C\n",
        encoding="utf-8",
    )
    assert _load_track_ids(f) == [
        "1234567890123456789012",
        "abcdefghijklmnopqrstuv",
    ]


def test_load_track_ids_ignores_headers_and_missing_file(tmp_path: Path) -> None:
    f = tmp_path / "songs not found.txt"
    f.write_text("Playlist: Something\nnot-an-id: x - y\n", encoding="utf-8")
    assert _load_track_ids(f) == []


# ---------------------------------------------------------------------------
# _async_main (mocked network/session layer)
# ---------------------------------------------------------------------------

def _args(tmp_path: Path, **overrides) -> argparse.Namespace:
    base = dict(
        config=str(tmp_path / "config.yml"),
        input=str(tmp_path / "songs not found.txt"),
        log=str(tmp_path / "import.log"),
        playlist=None,
    )
    base.update(overrides)
    return argparse.Namespace(**base)


def _fake_track(tid: str, name: str = "Song", artist: str = "Artist") -> dict:
    return {"id": tid, "name": name, "artists": [{"name": artist}]}


def _fake_tidal_track(tid: int, name: str = "Song") -> object:
    return type("T", (), {"id": tid, "name": name, "artists": [type("A", (), {"name": "Artist"})]})()


class _FakeUser:
    def __init__(self) -> None:
        self.created: list[str] = []

    def create_playlist(self, name: str, description: str) -> object:
        self.created.append(name)
        return type("P", (), {"name": name, "id": 999})()


class _FakeSession:
    def __init__(self) -> None:
        self.user = _FakeUser()


@pytest.fixture
def mocks(mocker, tmp_path: Path):
    """Patch the whole network boundary; returns handles for assertions."""
    (tmp_path / "songs not found.txt").write_text(
        "1234567890123456789012: Artist - Song A\n"
        "abcdefghijklmnopqrstuv: Artist - Song B\n",
        encoding="utf-8",
    )
    (tmp_path / "config.yml").write_text(
        "spotify:\n  client_id: cid\n  client_secret: sec\n  redirect_uri: http://x\n",
        encoding="utf-8",
    )

    class FakeConfig:
        spotify = {"client_id": "cid", "client_secret": "sec"}
        max_concurrency = 3
        rate_limit = 2

    class FakeSpotify:
        def __init__(self) -> None:
            self.tracks = {
                "1234567890123456789012": _fake_track("1234567890123456789012", "Song A"),
                "abcdefghijklmnopqrstuv": _fake_track("abcdefghijklmnopqrstuv", "Song B"),
            }

        def track(self, track_id: str) -> dict:
            return self.tracks[track_id]

    handles = {
        "config": FakeConfig(),
        "spotify_session": FakeSpotify(),
        "tidal_session": _FakeSession(),
        "searches": [],
    }

    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.load_config",
        return_value=handles["config"],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.open_spotify_session",
        return_value=handles["spotify_session"],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.open_tidal_session",
        return_value=handles["tidal_session"],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.get_default_caches",
        return_value=(object(), object()),
    )

    async def _fake_search(track, limiter, tidal, failure_cache=None):
        handles["searches"].append((track["id"], limiter))
        if track["id"] == "1234567890123456789012":
            return _fake_tidal_track(42)
        return None

    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.tidal_search",
        side_effect=_fake_search,
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.is_high_confidence_match",
        return_value=True,
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.match_confidence",
        return_value=(0.95, {}),
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.get_all_playlists",
        return_value=[],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.get_all_playlist_tracks",
        return_value=[],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.add_multiple_tracks_to_playlist",
    )
    return handles


def _summary_stats(capsys) -> dict:
    """The last NDJSON ``summary`` event captured on stdout."""
    events = [
        json.loads(l)
        for l in capsys.readouterr().out.splitlines()
        if l.startswith('{"type": "summary"')
    ]
    return events[-1]


def test_async_main_reimports_matches_and_emits_summary(mocks, tmp_path: Path, capsys) -> None:
    code = asyncio.run(_async_main(_args(tmp_path)))

    assert code == 0
    # One match recovered, one unresolved.
    stats = _summary_stats(capsys)
    assert stats["total"] == 2
    assert stats["matched"] == 1
    assert stats["not_found"] == 1

    # Destination playlist was created (no existing playlist matched).
    assert mocks["tidal_session"].user.created == ["Erdatz Favorites"]
    log_lines = (tmp_path / "import.log").read_text(encoding="utf-8")
    assert "Import completed." in log_lines
    assert "FOUND | 1234567890123456789012" in log_lines


def test_async_main_uses_rate_limited_search(mocks, tmp_path: Path) -> None:
    asyncio.run(_async_main(_args(tmp_path)))

    from spotify_to_tidal.infrastructure.rate_limiter import AsyncRateLimiter

    assert mocks["searches"], "expected searches to run"
    for _, limiter in mocks["searches"]:
        assert isinstance(limiter, AsyncRateLimiter)
        assert limiter.max_concurrency == 3
        assert limiter.rate_limit == 2


def test_async_main_respects_custom_playlist_target(mocks, tmp_path: Path, capsys) -> None:
    asyncio.run(_async_main(_args(tmp_path, playlist=["My Recovery"])))

    assert mocks["tidal_session"].user.created == ["My Recovery"]
    out = capsys.readouterr().out
    assert '"type": "summary"' in out


def test_async_main_uses_existing_playlist_when_found(
    mocker, mocks, tmp_path: Path, capsys
) -> None:
    existing = type("P", (), {"name": "Erdatz Favorites", "id": 7})()
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.get_all_playlists",
        return_value=[existing],
    )
    mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.get_all_playlist_tracks",
        return_value=[_fake_tidal_track(42)],
    )
    add_mock = mocker.patch(
        "spotify_to_tidal.scripts.reimport_not_found.add_multiple_tracks_to_playlist",
    )

    asyncio.run(_async_main(_args(tmp_path)))

    # Already-present match is skipped: nothing to add.
    assert mocks["tidal_session"].user.created == []
    add_mock.assert_not_called()
    stats = _summary_stats(capsys)
    assert stats["matched"] == 1
    assert stats["not_found"] == 1
