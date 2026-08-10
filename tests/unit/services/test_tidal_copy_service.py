"""Tests for the two-account Tidal copy service (stats + graceful cancel).

These exercise the REAL ``patches.add_multiple_tracks_to_playlist`` loop
(chunked adds with per-chunk cancel checks) through the public wrapper, so
the ``.cancel`` sentinel contract (D3 / SCN-004) is proven at the layer
that actually performs the copy.
"""

from __future__ import annotations

import pytest

from spotify_to_tidal.services.tidal_copy_service import (
    FAVORITES_SENTINEL,
    copy_tidal_playlist_between_accounts_wrapper,
)


def _track_ids(n: int):
    return [_Track(i) for i in range(n)]


class _Track:
    def __init__(self, tid: int):
        self.id = tid


def _patch_provider_helpers(mocker):
    """Neutralise provider I/O helpers the service imports."""
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.get_all_playlists")
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks")
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.tqdm", side_effect=lambda *a, **k: a[0])
    mocker.patch("spotify_to_tidal.providers.tidal.patches.safe_reparse")
    mocker.patch("spotify_to_tidal.providers.tidal.patches.tqdm", side_effect=lambda *a, **k: a[0])


def _playlist_add_ok(playlist):
    """playlist.add(chunk) accepts every track it is given."""
    playlist.add.side_effect = lambda chunk: list(chunk)


def test_favorites_copy_honours_cancel_with_partial_stats(mocker):
    """SCN-004 (service): cancel mid-copy stops at the next chunk boundary and
    reports the partial matched/total."""
    source = mocker.Mock()
    target = mocker.Mock()
    target.user.create_playlist.return_value = (playlist := mocker.Mock())
    _playlist_add_ok(playlist)
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        return_value=_track_ids(120),
    )

    calls = {"n": 0}

    def cancel_on_third_check() -> bool:
        calls["n"] += 1
        return calls["n"] >= 3

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported", cancel_check=cancel_on_third_check
    )

    assert stats == {"matched": 40, "total": 120, "not_found": 0, "cancelled": True}


def test_favorites_copy_full_success_stats(mocker):
    """Triangulation: no cancel → full matched/total, cancelled False."""
    source = mocker.Mock()
    target = mocker.Mock()
    target.user.create_playlist.return_value = (playlist := mocker.Mock())
    _playlist_add_ok(playlist)
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        return_value=_track_ids(120),
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported",
        cancel_check=lambda: False,
    )

    assert stats == {"matched": 120, "total": 120, "not_found": 0, "cancelled": False}


def test_named_playlist_copied_under_target_name(mocker):
    """SCN-002 (service): named source playlist → target playlist with the
    requested name and identical track ids."""
    source = mocker.Mock()
    target = mocker.Mock()
    source_playlist = mocker.Mock()
    source_playlist.name = "Chill"
    target_playlist = mocker.Mock()
    target.user.create_playlist.return_value = target_playlist
    _playlist_add_ok(target_playlist)
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlists",
        side_effect=[[source_playlist], []],
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks",
        return_value=_track_ids(5),
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, "Chill", "Chill2"
    )

    assert target.user.create_playlist.call_args.args[0] == "Chill2"
    copied = [c.args[0] for c in target_playlist.add.call_args_list]
    assert copied == [[0, 1, 2, 3, 4]]
    assert stats == {"matched": 5, "total": 5, "not_found": 0, "cancelled": False}


def test_missing_source_playlist_raises_value_error(mocker):
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlists",
        return_value=[],
    )

    with pytest.raises(ValueError, match="not found"):
        copy_tidal_playlist_between_accounts_wrapper(source, target, "Ghost", "Ghost2")


def test_no_new_tracks_returns_zero_stats(mocker):
    """All source tracks already present on target → zero-work success."""
    source = mocker.Mock()
    target = mocker.Mock()
    existing_playlist = mocker.Mock()
    existing_playlist.name = "Imported"
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        return_value=_track_ids(60),
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlists",
        return_value=[existing_playlist],
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks",
        return_value=_track_ids(60),
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported"
    )

    assert stats == {"matched": 0, "total": 0, "not_found": 0, "cancelled": False}


def test_favorites_target_cancel_per_50_tracks(mocker):
    """Copying into the target account's favorites checks cancel every 50
    tracks (D3) and reports the partial count."""
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        side_effect=[_track_ids(120), []],
    )

    calls = {"n": 0}

    def cancel_on_second_check() -> bool:
        calls["n"] += 1
        return calls["n"] >= 2

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, None, cancel_check=cancel_on_second_check
    )

    assert stats == {"matched": 50, "total": 120, "not_found": 0, "cancelled": True}


def test_favorites_add_failures_counted_as_not_found(mocker):
    """Favorites add that always fails → counted as not_found, no exception.

    RuntimeError is non-retryable for ``repeat_on_request_error`` (only
    Tidal 429s / HTTP 5xx / connection errors are), so it surfaces
    immediately and the service counts the track as not found without
    sleeping through backoff.
    """
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        side_effect=[_track_ids(3), []],
    )
    target.user.favorites.add_track.side_effect = RuntimeError("add failed")

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, None
    )

    assert stats == {"matched": 0, "total": 3, "not_found": 3, "cancelled": False}
    assert target.user.favorites.add_track.call_count == 3
