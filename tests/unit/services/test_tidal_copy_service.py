"""Tests for the two-account Tidal copy service (stats + graceful cancel).

These exercise the REAL ``patches.add_multiple_tracks_to_playlist`` loop
(chunked adds with per-chunk cancel checks) through the public wrapper, so
the ``.cancel`` sentinel contract (D3 / SCN-004) is proven at the layer
that actually performs the copy.
"""

from __future__ import annotations

import json

import pytest

from spotify_to_tidal.services.tidal_copy_service import (
    FAVORITES_SENTINEL,
    copy_tidal_playlist_between_accounts_wrapper,
    normalize_playlist_name,
)


def _track_ids(n: int, start: int = 0):
    return [_Track(i) for i in range(start, start + n)]


class _Artist:
    def __init__(self, name: str):
        self.name = name


class _Track:
    def __init__(self, tid: int):
        self.id = tid
        self.name = f"Track {tid}"
        self.artists = [_Artist(f"Artist {tid}")]


class _TqdmStub:
    """Neutralise tqdm: iterable calls pass through; total= calls (the
    pipeline-style bars) become a stub with the bar surface (n/refresh/close)."""

    def __init__(self, total=None):
        self.total = total
        self.n = 0

    def refresh(self) -> None:
        return None

    def close(self) -> None:
        return None


def _patch_provider_helpers(mocker):
    """Neutralise provider I/O helpers the service imports.

    ``get_all_playlist_tracks`` is used in two places: the source playlist
    loads here (``tidal_copy_service``) and the destination loads in the
    shared module (``services.tidal_destination``), so both are patched.
    """
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.get_all_playlists")
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks")
    mocker.patch("spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks")
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.tqdm",
        side_effect=lambda *a, **k: a[0] if a else _TqdmStub(k.get("total")),
    )
    mocker.patch("spotify_to_tidal.providers.tidal.patches.safe_reparse")
    mocker.patch("spotify_to_tidal.providers.tidal.patches.tqdm", side_effect=lambda *a, **k: a[0])


def _playlist_add_ok(playlist):
    """playlist.add(chunk) accepts every track it is given."""
    playlist.add.side_effect = lambda chunk: list(chunk)


def _empty_stats(skipped=0, source_total=0):
    return {
        "matched": 0,
        "total": 0,
        "not_found": 0,
        "cancelled": False,
        "skipped": skipped,
        "source_total": source_total,
        "failed": [],
    }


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

    assert stats == {
        "matched": 40,
        "total": 120,
        "not_found": 0,
        "cancelled": True,
        "skipped": 0,
        "source_total": 120,
        "failed": [],
    }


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

    assert stats == {
        "matched": 120,
        "total": 120,
        "not_found": 0,
        "cancelled": False,
        "skipped": 0,
        "source_total": 120,
        "failed": [],
    }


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
    assert stats == {
        "matched": 5,
        "total": 5,
        "not_found": 0,
        "cancelled": False,
        "skipped": 0,
        "source_total": 5,
        "failed": [],
    }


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
    """All source tracks already present on target → zero-work success that
    still reports how many were skipped (dedup feedback)."""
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
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=_track_ids(60),
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported"
    )

    assert stats == _empty_stats(skipped=60, source_total=60)


def test_playlist_copy_skips_tracks_already_in_destination(mocker):
    """The user scenario: source playlist with 2000 tracks, destination
    playlist already holds 1500 of them → only the 500 new ones are sent to
    the API, and the stats report the dedup (skipped=1500, source_total=2000)."""
    source = mocker.Mock()
    target = mocker.Mock()
    source_playlist = mocker.Mock()
    source_playlist.name = "Big Mix"
    target_playlist = mocker.Mock()
    target_playlist.name = "Big Mix"
    _playlist_add_ok(target_playlist)
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlists",
        side_effect=[[source_playlist], [target_playlist]],
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks",
        return_value=_track_ids(2000),
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=_track_ids(1500),
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, "Big Mix", "Big Mix"
    )

    # Solo los 500 ids nuevos llegan a playlist.add.
    sent = [tid for call in target_playlist.add.call_args_list for tid in call.args[0]]
    assert sent == list(range(1500, 2000))
    assert stats == {
        "matched": 500,
        "total": 500,
        "not_found": 0,
        "cancelled": False,
        "skipped": 1500,
        "source_total": 2000,
        "failed": [],
    }


def test_favorites_target_skips_already_favorited(mocker):
    """Copying into the target account's favorites: tracks already favorited
    there are skipped and reported."""
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        side_effect=[_track_ids(10), _track_ids(4)],
    )

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, None
    )

    assert stats == {
        "matched": 6,
        "total": 6,
        "not_found": 0,
        "cancelled": False,
        "skipped": 4,
        "source_total": 10,
        "failed": [],
    }
    sent = [c.args[0] for c in target.user.favorites.add_track.call_args_list]
    assert sent == [4, 5, 6, 7, 8, 9]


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

    assert stats == {
        "matched": 50,
        "total": 120,
        "not_found": 0,
        "cancelled": True,
        "skipped": 0,
        "source_total": 120,
        "failed": [],
    }


# --- PROGRESS: progreso en vivo a stderr (contrato de la app de escritorio) ---
def test_favorites_copy_emits_progress_lines(mocker, capsys):
    """The playlist path streams PROGRESS lines to stderr (every chunk and
    the final count) so the desktop app can render live progress."""
    source = mocker.Mock()
    target = mocker.Mock()
    target.user.create_playlist.return_value = (playlist := mocker.Mock())
    _playlist_add_ok(playlist)
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        return_value=_track_ids(25),
    )

    copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported",
        cancel_check=lambda: False,
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 20 25 0", "PROGRESS 25 25 0"]


def test_favorites_target_emits_progress_lines(mocker, capsys):
    """The favorites-target path (destination account's heart) streams
    PROGRESS every 10 tracks and at the end."""
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        side_effect=[_track_ids(22), []],
    )

    copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, None,
    )

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 10 22 0", "PROGRESS 20 22 0", "PROGRESS 22 22 0"]


# --- Dedup feedback: la línea "skipped" llega a stderr (la ve el log de la app)
def test_skipped_tracks_are_announced_on_stderr(mocker, capsys):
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
        "spotify_to_tidal.services.tidal_destination.get_all_playlist_tracks",
        return_value=_track_ids(60),
    )

    copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, "Imported"
    )

    err = capsys.readouterr().err
    assert "60 tracks already exist in the destination and were skipped" in err


# --- Failed tracks: el detalle (id, nombre, artista) llega a stats y al archivo
def test_playlist_refused_track_reported_with_details(mocker, capsys):
    """A track the Tidal API refuses after retries lands in stats['failed']
    with id/name/artist and in the not-found export file."""
    source = mocker.Mock()
    target = mocker.Mock()
    source_playlist = mocker.Mock()
    source_playlist.name = "Chill"
    target_playlist = mocker.Mock()
    target.user.create_playlist.return_value = target_playlist
    _patch_provider_helpers(mocker)
    writer = mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.write_not_found_txt"
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlists",
        side_effect=[[source_playlist], []],
    )
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_playlist_tracks",
        return_value=_track_ids(25),
    )

    def add_side(chunk):
        # Tidal rechaza la pista 24: el chunk vuelve sin ella y el retry
        # individual de la pista también devuelve vacío.
        if 24 in chunk:
            return [t for t in chunk if t != 24]
        return list(chunk)

    target_playlist.add.side_effect = add_side

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, "Chill", "Chill2"
    )

    assert stats["matched"] == 24
    assert stats["total"] == 25
    assert stats["not_found"] == 1
    assert stats["skipped"] == 0
    assert stats["source_total"] == 25
    assert stats["failed"] == [{"id": 24, "name": "Track 24", "artist": "Artist 24"}]
    # El archivo de no copiadas usa la convención <id>: <artists> - <title>.
    assert writer.call_args.args[0] == [
        {
            "source_id": "24",
            "source_artists": ["Artist 24"],
            "source_title": "Track 24",
        }
    ]
    assert writer.call_args.args[1] == "Chill2"
    # Y la línea legible (nombre - artista) llega a stderr para el log de la app.
    assert "Could not copy 1 tracks: Track 24 - Artist 24" in capsys.readouterr().err


def test_favorites_add_failures_reported_with_details(mocker):
    """Favorites add that always fails → counted as not_found with details."""
    source = mocker.Mock()
    target = mocker.Mock()
    _patch_provider_helpers(mocker)
    mocker.patch(
        "spotify_to_tidal.services.tidal_copy_service.get_all_favorites",
        side_effect=[_track_ids(3), []],
    )
    mocker.patch("spotify_to_tidal.services.tidal_copy_service.write_not_found_txt")
    target.user.favorites.add_track.side_effect = RuntimeError("add failed")

    stats = copy_tidal_playlist_between_accounts_wrapper(
        source, target, FAVORITES_SENTINEL, None
    )

    assert stats == {
        "matched": 0,
        "total": 3,
        "not_found": 3,
        "cancelled": False,
        "skipped": 0,
        "source_total": 3,
        "failed": [
            {"id": 0, "name": "Track 0", "artist": "Artist 0"},
            {"id": 1, "name": "Track 1", "artist": "Artist 1"},
            {"id": 2, "name": "Track 2", "artist": "Artist 2"},
        ],
    }
    assert target.user.favorites.add_track.call_count == 3


# --- normalize_playlist_name: "My Collection" / "Mi colección" → sentinel
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("My Collection", FAVORITES_SENTINEL),
        ("my collection", FAVORITES_SENTINEL),
        ("MY COLLECTION", FAVORITES_SENTINEL),
        ("Mi colección", FAVORITES_SENTINEL),
        ("  My Collection  ", FAVORITES_SENTINEL),
        (None, None),
        ("", None),
        ("   ", None),
        ("Real Playlist", "Real Playlist"),
        ("  Chill  ", "Chill"),
        ("Favorites / Tracks", FAVORITES_SENTINEL),
    ],
)
def test_normalize_playlist_name(raw, expected):
    """Tidal's default personal playlist label maps to the favorites sentinel;
    every other name is returned trimmed; None/empty stays None."""
    assert normalize_playlist_name(raw) == expected
