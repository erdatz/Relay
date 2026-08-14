"""Tests for the shared Tidal destination module (``services.tidal_destination``).

Covers the single implementation of the destination flow the three sync
services use: find-or-create, load existing, dedupe and add-missing, plus
the diff-rewrite variant and the shared PROGRESS emitter.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from spotify_to_tidal.services import tidal_destination as destination


def _track(tid: int):
    return type("T", (), {"id": tid})()


def _playlist(name: str):
    return type("P", (), {"name": name})()


# --- dedupe_ids --------------------------------------------------------------
def test_dedupe_ids_filters_existing_preserving_order():
    assert destination.dedupe_ids([1, 2, 3, 4], {2, 4}) == [1, 3]


def test_dedupe_ids_empty_cases():
    assert destination.dedupe_ids([], {1, 2}) == []
    assert destination.dedupe_ids([1, 2], set()) == [1, 2]
    assert destination.dedupe_ids([1, 2], {1, 2}) == []


# --- emit_progress -----------------------------------------------------------
def test_emit_progress_writes_ndjson_event_to_stdout(capsys):
    destination.emit_progress(3, 10, 2)
    captured = capsys.readouterr()
    # Evento NDJSON en stdout (el shell lo reemite a la UI como PROGRESS).
    assert json.loads(captured.out) == {
        "type": "progress",
        "matched": 3,
        "total": 10,
        "not_found": 2,
    }
    assert captured.err == ""


# --- load_or_create_playlist (Spotify sync variant) --------------------------
def test_load_or_create_uses_pre_resolved_and_loads_tracks(mocker):
    tidal_session = mocker.Mock()
    pre_resolved = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=[_track(1), _track(2)],
    )

    playlist, existing_tracks = asyncio.run(
        destination.load_or_create_playlist(
            tidal_session, "Name", "desc", pre_resolved
        )
    )

    assert playlist is pre_resolved
    assert [t.id for t in existing_tracks] == [1, 2]
    tidal_session.user.create_playlist.assert_not_called()


def test_load_or_create_creates_when_pre_resolved_is_none(mocker):
    tidal_session = mocker.Mock()
    created = mocker.Mock()
    tidal_session.user.create_playlist.return_value = created

    playlist, existing_tracks = asyncio.run(
        destination.load_or_create_playlist(tidal_session, "Name", "desc", None)
    )

    assert playlist is created
    assert existing_tracks == []
    tidal_session.user.create_playlist.assert_called_once_with("Name", "desc")


# --- find_or_create_playlist (YT sync + Tidal copy variant) ------------------
def test_find_or_create_finds_by_name_in_existing(mocker):
    target = _playlist("Chill")
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=[_track(7)],
    )

    playlist, existing_tracks = asyncio.run(
        destination.find_or_create_playlist(
            mocker.Mock(), "Chill", "desc", existing_playlists=[_playlist("A"), target]
        )
    )

    assert playlist is target
    assert [t.id for t in existing_tracks] == [7]


def test_find_or_create_creates_when_name_missing(mocker):
    tidal_session = mocker.Mock()
    created = mocker.Mock()
    tidal_session.user.create_playlist.return_value = created

    playlist, existing_tracks = asyncio.run(
        destination.find_or_create_playlist(
            tidal_session,
            "New",
            "desc",
            existing_playlists=[_playlist("A")],
        )
    )

    assert playlist is created
    assert existing_tracks == []
    tidal_session.user.create_playlist.assert_called_once_with("New", "desc")


def test_find_or_create_lists_playlists_when_not_given(mocker):
    tidal_session = mocker.Mock()
    target = mocker.Mock()
    target.name = "Chill"
    tidal_session.user.playlists.return_value = [target]
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=[],
    )

    playlist, _ = asyncio.run(
        destination.find_or_create_playlist(tidal_session, "Chill", "desc")
    )

    assert playlist is target
    tidal_session.user.playlists.assert_called_once()


def test_find_or_create_wrap_errors_on_listing_failure(mocker):
    tidal_session = mocker.Mock()
    tidal_session.user.playlists.side_effect = RuntimeError("network dead")

    with pytest.raises(RuntimeError, match="refusing to create a duplicate playlist"):
        asyncio.run(
            destination.find_or_create_playlist(
                tidal_session, "Chill", "desc", wrap_errors=True
            )
        )


def test_find_or_create_no_wrap_errors_propagates_raw(mocker):
    tidal_session = mocker.Mock()
    tidal_session.user.playlists.side_effect = RuntimeError("network dead")

    with pytest.raises(RuntimeError, match="network dead"):
        asyncio.run(
            destination.find_or_create_playlist(tidal_session, "Chill", "desc")
        )


def test_find_or_create_wrap_errors_on_loading_failure(mocker):
    tidal_session = mocker.Mock()
    tidal_session.user.playlists.return_value = [_playlist("Chill")]
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        side_effect=RuntimeError("network dead"),
    )

    with pytest.raises(RuntimeError, match="refusing to re-add duplicates"):
        asyncio.run(
            destination.find_or_create_playlist(
                tidal_session, "Chill", "desc", wrap_errors=True
            )
        )


def test_find_or_create_governs_listing_and_loading(mocker):
    class RecordingGovernor:
        def __init__(self):
            self.functions = []

        def call(self, function, *args, **kwargs):
            self.functions.append(function)
            return function(*args, **kwargs)

    tidal_session = mocker.Mock()
    target = mocker.Mock()
    target.name = "Chill"
    target.tracks.return_value = [_track(1)]
    tidal_session.user.playlists.return_value = [target]
    governor = RecordingGovernor()
    # The destination takes the async governor interface; sync governors
    # (like the adaptive one) are wrapped by the caller, as the YT sync
    # service does in production.
    async_governor = destination.AsyncGovernor(governor)

    playlist, existing_tracks = asyncio.run(
        destination.find_or_create_playlist(
            tidal_session, "Chill", "desc", request_governor=async_governor
        )
    )

    assert tidal_session.user.playlists in governor.functions
    assert target.tracks in governor.functions
    assert playlist is target
    assert [t.id for t in existing_tracks] == [1]


# --- add_missing_tracks ------------------------------------------------------
def test_add_missing_tracks_noop_on_empty():
    assert asyncio.run(destination.add_missing_tracks(None, [])) == (0, 0, False, [])


def test_add_missing_tracks_delegates_to_provider(mocker):
    playlist = mocker.Mock()
    provider = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist",
        return_value=(2, 1, False, [3]),
    )

    result = asyncio.run(destination.add_missing_tracks(playlist, [1, 2, 3]))

    assert result == (2, 1, False, [3])
    provider.assert_called_once_with(playlist, [1, 2, 3])


def test_add_missing_tracks_passes_cancel_progress_and_governor(mocker):
    playlist = mocker.Mock()
    provider = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist",
        return_value=(0, 0, False, []),
    )
    cancel = lambda: False
    progress = lambda *a, **k: None
    governor = mocker.Mock()

    asyncio.run(
        destination.add_missing_tracks(
            playlist,
            [1],
            cancel_check=cancel,
            progress_cb=progress,
            request_governor=governor,
        )
    )

    provider.assert_called_once_with(
        playlist, [1], cancel_check=cancel, progress_cb=progress,
        request_governor=governor,
    )


# --- rewrite_playlist_contents (diff-rewrite variant) -------------------------
def test_rewrite_same_content_is_noop(mocker):
    playlist = mocker.Mock()
    add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )
    clear = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.clear_tidal_playlist"
    )
    remove = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.remove_tracks_from_playlist"
    )

    asyncio.run(destination.rewrite_playlist_contents(playlist, [1, 2], [1, 2]))

    add.assert_not_called()
    clear.assert_not_called()
    remove.assert_not_called()


def test_rewrite_reorder_is_the_only_destructive_path(mocker):
    playlist = mocker.Mock()
    add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )
    clear = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.clear_tidal_playlist"
    )
    remove = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.remove_tracks_from_playlist"
    )

    asyncio.run(destination.rewrite_playlist_contents(playlist, [1, 2, 3], [3, 2, 1]))

    clear.assert_called_once()
    add.assert_called_once_with(playlist, [3, 2, 1])
    remove.assert_not_called()


def test_rewrite_mixed_diff_removes_and_adds(mocker):
    playlist = mocker.Mock()
    add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )
    clear = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.clear_tidal_playlist"
    )
    remove = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.remove_tracks_from_playlist"
    )

    asyncio.run(destination.rewrite_playlist_contents(playlist, [1, 2, 3], [2, 4]))

    remove.assert_called_once_with(playlist, [0, 2])  # índices de los tracks 1 y 3
    add.assert_called_once_with(playlist, [4])
    clear.assert_not_called()


def test_rewrite_dropped_only_removes_in_place(mocker):
    playlist = mocker.Mock()
    add = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.add_multiple_tracks_to_playlist"
    )
    remove = mocker.patch(
        "spotify_to_tidal.services.tidal_destination.remove_tracks_from_playlist"
    )

    asyncio.run(destination.rewrite_playlist_contents(playlist, [1, 2, 3], [1, 3]))

    remove.assert_called_once_with(playlist, [1])
    add.assert_not_called()
