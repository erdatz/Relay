"""Tests for the diff-based Tidal playlist rewrite in ``sync_playlist``.

The legacy clear-then-rewrite default could delete previously-synced tracks
whenever the order differed or a transient search failure dropped entries
from the new list. These tests pin the non-destructive behaviour:
add-only, remove-only, mixed diffs, and the single remaining destructive
path (pure reorder, which Tidal cannot express otherwise).

The rewrite lives in ``services.tidal_destination.rewrite_playlist_contents``
(single implementation shared by the services); these tests drive it through
the public ``sync_playlist`` to pin the end-to-end behaviour.
"""

from __future__ import annotations

import asyncio

import pytest

from spotify_to_tidal.services import spotify_sync_service as svc
from spotify_to_tidal.services import tidal_destination as destination


def _fake_tidal_track(tid: int):
    return type("T", (), {"id": tid, "available": True})()


def _fake_spotify_track(sid: str):
    return {"id": sid, "name": "Song", "artists": [{"name": "A"}]}


def _run_sync_playlist(mocker, old_ids, new_ids):
    """Drive ``sync_playlist`` with fakes and return the mock call records."""
    spotify_session = mocker.Mock()
    tidal_session = mocker.Mock()
    tidal_playlist = mocker.Mock()
    config = mocker.Mock()

    async def _fetch_playlist_tracks(session, playlist):
        return [_fake_spotify_track(f"sp{i}") for i in range(len(new_ids))]

    async def _fetch_old_tracks(playlist):
        return [_fake_tidal_track(t) for t in old_ids]

    mocker.patch.object(svc, "fetch_playlist_tracks", new=_fetch_playlist_tracks)
    mocker.patch.object(
        destination,
        "get_all_playlist_tracks",
        new=lambda p: asyncio.sleep(0) or _fetch_old_tracks(p) if False else _fetch_old_tracks(p),
    )
    mocker.patch.object(svc, "populate_track_match_cache", return_value=None)
    mocker.patch.object(svc, "search_new_tracks_on_tidal", new=lambda *a, **k: asyncio.sleep(0))
    mocker.patch.object(
        svc,
        "get_tracks_for_new_tidal_playlist",
        new=lambda tracks, cache: list(new_ids),
    )
    add_mock = mocker.patch.object(destination, "add_multiple_tracks_to_playlist")
    clear_mock = mocker.patch.object(destination, "clear_tidal_playlist")
    remove_mock = mocker.patch.object(destination, "remove_tracks_from_playlist")

    stats = asyncio.run(
        svc.sync_playlist(
            spotify_session, tidal_session, {"name": "P", "description": ""},
            tidal_playlist, config, mocker.Mock(), mocker.Mock(),
        )
    )
    return stats, add_mock, clear_mock, remove_mock


def test_no_changes_writes_nothing(mocker):
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2, 3], new_ids=[1, 2, 3]
    )
    assert stats["total"] == 3
    add_mock.assert_not_called()
    clear_mock.assert_not_called()
    remove_mock.assert_not_called()


def test_append_only_adds_new_tracks(mocker):
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2, 3], new_ids=[1, 2, 3, 4]
    )
    assert add_mock.call_count == 1
    assert add_mock.call_args.args[1] == [4]
    clear_mock.assert_not_called()
    remove_mock.assert_not_called()


def test_dropped_tracks_removed_in_place(mocker):
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2, 3], new_ids=[1, 3]
    )
    assert remove_mock.call_count == 1
    assert remove_mock.call_args.args[1] == [1]  # índice del track 2
    add_mock.assert_not_called()
    clear_mock.assert_not_called()


def test_mixed_diff_removes_and_adds(mocker):
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2, 3], new_ids=[2, 4]
    )
    assert remove_mock.call_count == 1
    assert remove_mock.call_args.args[1] == [0, 2]  # índices de los tracks 1 y 3
    assert add_mock.call_count == 1
    assert add_mock.call_args.args[1] == [4]
    clear_mock.assert_not_called()


def test_pure_reorder_is_the_only_destructive_path(mocker):
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2, 3], new_ids=[3, 2, 1]
    )
    clear_mock.assert_called_once()
    assert add_mock.call_count == 1
    assert add_mock.call_args.args[1] == [3, 2, 1]
    remove_mock.assert_not_called()


def test_search_failure_does_not_delete_existing_tracks(mocker):
    """A transient search failure drops a NEW track from new_ids; the old
    tracks must survive (the legacy clear+rewrite deleted them)."""
    stats, add_mock, clear_mock, remove_mock = _run_sync_playlist(
        mocker, old_ids=[1, 2], new_ids=[1, 2]  # el track nuevo nunca se encontró
    )
    add_mock.assert_not_called()
    clear_mock.assert_not_called()
    remove_mock.assert_not_called()
    assert stats["total"] == 2
