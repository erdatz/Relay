"""Tests for the Tidal favorites → playlist export (single account, F2b).

Covers the SUMMARY stats contract (REQ-004) the CLI now emits: the
service returns ``{"total", "matched", "not_found"}`` for both the
create-new and update-existing paths, and the CLI command wraps failures
in the SUMMARY error contract.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.services.tidal_export_service import tidal_favorites_to_playlist
from spotify_to_tidal.cli.commands.tidal_favorites import run_export_favorites


def _fake_track(tid: int) -> object:
    return type("T", (), {"id": tid, "name": f"Song {tid}", "artists": []})()


def _fake_playlist(tid: int, name: str, num_tracks: int = 0) -> object:
    return type("P", (), {"id": tid, "name": name, "num_tracks": num_tracks})()


class _FakeFavorites:
    def __init__(self, tracks) -> None:
        self._tracks = tracks

    async def tracks(self, order=None, limit=None, offset=None):
        return self._tracks


class _FakeUser:
    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []

    def create_playlist(self, name: str, description: str) -> object:
        self.created.append((name, description))
        return _fake_playlist(999, name)


class _FakeSession:
    def __init__(self, favorites) -> None:
        self.user = _FakeUser()
        self.user.favorites = _FakeFavorites(favorites)


def _run(session, playlist_name, mocker, existing=None, existing_tracks=None):
    import asyncio

    mocker.patch(
        "spotify_to_tidal.services.tidal_export_service.get_all_favorites",
        return_value=session.user.favorites._tracks,
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_export_service.get_all_playlists",
        return_value=[existing] if existing else [],
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_export_service.get_all_playlist_tracks",
        return_value=existing_tracks or [],
    )
    add_mock = mocker.patch(
        "spotify_to_tidal.services.tidal_export_service.add_multiple_tracks_to_playlist",
    )
    stats = asyncio.run(tidal_favorites_to_playlist(session, playlist_name))
    return stats, add_mock


def test_creates_playlist_and_reports_stats(mocker):
    session = _FakeSession([_fake_track(1), _fake_track(2), _fake_track(3)])
    stats, add_mock = _run(session, "Mi colección", mocker)

    assert session.user.created == [("Mi colección", "My Tidal favorites — exported playlist")]
    assert add_mock.call_args.args[1] == [1, 2, 3]
    assert stats == {"total": 3, "matched": 3, "not_found": 0}


def test_updates_existing_playlist_skipping_present_tracks(mocker):
    session = _FakeSession([_fake_track(1), _fake_track(2), _fake_track(3)])
    existing = _fake_playlist(7, "Mi colección")
    stats, add_mock = _run(
        session, "Mi colección", mocker,
        existing=existing, existing_tracks=[_fake_track(1)],
    )

    assert session.user.created == []  # no se creó
    assert add_mock.call_args.args[1] == [2, 3]  # solo los faltantes
    assert stats == {"total": 3, "matched": 3, "not_found": 0}


def test_up_to_date_playlist_reports_matched_without_adds(mocker):
    session = _FakeSession([_fake_track(1), _fake_track(2)])
    existing = _fake_playlist(7, "Mi colección")
    stats, add_mock = _run(
        session, "Mi colección", mocker,
        existing=existing, existing_tracks=[_fake_track(1), _fake_track(2)],
    )

    add_mock.assert_not_called()
    assert stats == {"total": 2, "matched": 2, "not_found": 0}


# --- CLI command ------------------------------------------------------------

def _make_ctx(playlist_name="Mi colección"):
    return SimpleNamespace(
        args=SimpleNamespace(tidal_favorites_to_playlist=playlist_name),
        config=SimpleNamespace(spotify=None),
    )


def _summary_lines(capsys) -> list[dict]:
    """Every NDJSON ``summary`` event captured on stdout."""
    out = capsys.readouterr().out
    return [
        json.loads(l)
        for l in out.splitlines()
        if l.startswith('{"type": "summary"')
    ]


def test_cli_emits_summary(mocker, capsys):
    session = _FakeSession([_fake_track(1)])
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_favorites.open_tidal_session",
        return_value=session,
    )
    session.check_login = lambda: True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_favorites.tidal_favorites_to_playlist_wrapper",
        return_value={"total": 1, "matched": 1, "not_found": 0},
    )

    run_export_favorites(_make_ctx())

    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "ok"
    assert summaries[0]["matched"] == 1


def test_cli_emits_error_summary_on_failure(mocker, capsys):
    session = _FakeSession([])
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_favorites.open_tidal_session",
        return_value=session,
    )
    session.check_login = lambda: True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_favorites.tidal_favorites_to_playlist_wrapper",
        side_effect=RuntimeError("boom"),
    )

    with pytest.raises(SystemExit):
        run_export_favorites(_make_ctx())

    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "error"
