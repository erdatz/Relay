"""Tests for :mod:`spotify_to_tidal.providers.tidal.patches`."""

import pytest

from spotify_to_tidal.providers.tidal.patches import (
    add_multiple_tracks_to_playlist,
    clear_tidal_playlist,
)


class _FakePlaylist:
    def __init__(self, num_tracks):
        self.num_tracks = num_tracks
        self._etag = "etag"
        self._base_url = "https://fake"
        self.id = "pl1"

    def _reparse(self):
        return True

    def add(self, track_ids):
        return list(track_ids)


def test_clear_tidal_playlist_aborts_when_deletes_never_shrink(mocker, capsys):
    """A persistent DELETE failure must not loop forever."""
    playlist = _FakePlaylist(num_tracks=40)
    mocker.patch(
        "spotify_to_tidal.providers.tidal.patches.remove_indices_from_playlist",
        side_effect=RuntimeError("delete failed"),
    )
    mocker.patch.object(playlist, "_reparse", return_value=True)
    clear_tidal_playlist(playlist, chunk_size=20)
    out = capsys.readouterr().out
    assert "aborting clear" in out


def test_add_multiple_tracks_retries_chunk_before_individual(mocker):
    playlist = _FakePlaylist(num_tracks=0)
    add = mocker.patch.object(
        playlist, "add", side_effect=[RuntimeError("boom"), [1, 2]]
    )
    mocker.patch.object(playlist, "_reparse", return_value=True)
    matched, not_found, cancelled, failed_ids = add_multiple_tracks_to_playlist(
        playlist, [1, 2], chunk_size=2
    )
    assert matched == 2
    assert not_found == 0
    assert cancelled is False
    assert failed_ids == []
    assert add.call_count == 2


def test_add_multiple_tracks_routes_reparse_and_add_through_governor(mocker):
    class RecordingGovernor:
        def __init__(self):
            self.functions = []

        def call(self, function, *args, **kwargs):
            self.functions.append(function)
            return function(*args, **kwargs)

    playlist = _FakePlaylist(num_tracks=0)
    governor = RecordingGovernor()

    matched, not_found, cancelled, failed_ids = add_multiple_tracks_to_playlist(
        playlist,
        [1, 2],
        request_governor=governor,
    )

    assert (matched, not_found, cancelled, failed_ids) == (2, 0, False, [])
    assert playlist._reparse in governor.functions
    assert playlist.add in governor.functions


def test_governor_preserves_second_attempt_for_silent_single_track_refusal(mocker):
    class RecordingGovernor:
        def call(self, function, *args, **kwargs):
            return function(*args, **kwargs)

    playlist = _FakePlaylist(num_tracks=0)
    add = mocker.patch.object(playlist, "add", return_value=[])

    matched, not_found, _, failed_ids = add_multiple_tracks_to_playlist(
        playlist,
        [99],
        request_governor=RecordingGovernor(),
    )

    assert matched == 0
    assert not_found == 1
    assert failed_ids == [99]
    # One chunk call, then the legacy two attempts for a silent single refusal.
    assert add.call_count == 3


def test_add_multiple_tracks_counts_not_found_after_retries(mocker):
    """A track that every retry refuses is counted as not found exactly once.

    NOTE: the spec draft mocked ``add`` with ``return_value=[]``, but the
    per-track retry counts a silent ``[]`` return as a match (only an
    exception falls through to the ``else``). With an always-raising mock
    the real control flow is: chunk add tries twice, then the per-track
    add tries twice → 4 calls, 1 not_found (the call count the spec's
    NOTE predicted).
    """
    playlist = _FakePlaylist(num_tracks=0)
    add = mocker.patch.object(
        playlist, "add", side_effect=RuntimeError("add failed")
    )
    mocker.patch.object(playlist, "_reparse", return_value=True)
    matched, not_found, cancelled, failed_ids = add_multiple_tracks_to_playlist(
        playlist, [99], chunk_size=1
    )
    assert matched == 0
    assert not_found == 1
    assert failed_ids == [99]
    # chunk: 2 attempts (raise, raise → fallthrough with added=[]) then
    # per-track: 2 attempts (raise, raise → else → not_found)
    assert add.call_count == 4


def test_safe_reparse_succeeds_after_retries(mocker):
    """Transient reparse failures must be retried with backoff."""
    from spotify_to_tidal.providers.tidal.patches import safe_reparse

    mocker.patch("spotify_to_tidal.providers.tidal.patches.time.sleep")
    playlist = _FakePlaylist(num_tracks=5)
    reparse = mocker.patch.object(
        playlist, "_reparse", side_effect=[RuntimeError("etag"), RuntimeError("etag"), True]
    )
    assert safe_reparse(playlist, retries=5) is True
    assert reparse.call_count == 3


def test_safe_reparse_gives_up_after_retries(mocker):
    from spotify_to_tidal.providers.tidal.patches import safe_reparse

    mocker.patch("spotify_to_tidal.providers.tidal.patches.time.sleep")
    playlist = _FakePlaylist(num_tracks=5)
    reparse = mocker.patch.object(
        playlist, "_reparse", side_effect=RuntimeError("always down")
    )
    assert safe_reparse(playlist, retries=3) is False
    assert reparse.call_count == 3


def test_remove_tracks_descending_chunks(mocker):
    """Indices must be processed highest-first so earlier indices stay valid."""
    from spotify_to_tidal.providers.tidal.patches import remove_tracks_from_playlist

    playlist = _FakePlaylist(num_tracks=10)
    mocker.patch.object(playlist, "_reparse", return_value=True)
    remove = mocker.patch(
        "spotify_to_tidal.providers.tidal.patches.remove_indices_from_playlist"
    )

    remove_tracks_from_playlist(playlist, [1, 5, 3], chunk_size=2)

    calls = [c.args[1] for c in remove.call_args_list]
    assert calls == [[5, 3], [1]]  # descendente, en chunks


def test_remove_tracks_retries_then_raises(mocker):
    from spotify_to_tidal.providers.tidal.patches import remove_tracks_from_playlist

    playlist = _FakePlaylist(num_tracks=10)
    mocker.patch.object(playlist, "_reparse", return_value=True)
    mocker.patch(
        "spotify_to_tidal.providers.tidal.patches.remove_indices_from_playlist",
        side_effect=RuntimeError("delete failed"),
    )
    mocker.patch("spotify_to_tidal.providers.tidal.patches.time.sleep")

    with pytest.raises(RuntimeError, match="Could not remove"):
        remove_tracks_from_playlist(playlist, [1])


def test_add_multiple_tracks_reports_progress_per_chunk(mocker):
    """progress_cb is called after every chunk with (matched, total, not_found)
    so callers can stream live progress (the PROGRESS contract)."""
    playlist = _FakePlaylist(num_tracks=0)
    mocker.patch.object(playlist, "_reparse", return_value=True)
    calls = []

    matched, not_found, cancelled, failed_ids = add_multiple_tracks_to_playlist(
        playlist,
        [1, 2, 3, 4, 5],
        chunk_size=2,
        progress_cb=lambda m, t, n: calls.append((m, t, n)),
    )

    assert matched == 5
    assert not_found == 0
    assert cancelled is False
    assert calls == [(2, 5, 0), (4, 5, 0), (5, 5, 0)]


def test_add_multiple_tracks_progress_counts_not_found(mocker):
    """A refused track is reflected in the progress callback's not_found."""
    playlist = _FakePlaylist(num_tracks=0)
    mocker.patch.object(playlist, "add", side_effect=RuntimeError("refused"))
    mocker.patch.object(playlist, "_reparse", return_value=True)
    calls = []

    matched, not_found, cancelled, failed_ids = add_multiple_tracks_to_playlist(
        playlist,
        [99],
        chunk_size=1,
        progress_cb=lambda m, t, n: calls.append((m, t, n)),
    )

    assert matched == 0
    assert not_found == 1
    assert calls == [(0, 1, 1)]
