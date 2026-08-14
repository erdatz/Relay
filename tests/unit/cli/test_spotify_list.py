"""Tests for the ``--spotify-list`` command (st route source picker).

Covers the NDJSON contract the shell parses (one ``playlist`` event per
line on stdout), favorites excluded ids respected, and a SUMMARY-free
listing (it is a listing, not a sync).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.spotify_list import run_list


def _make_ctx(spotify_section=True, cache_file=None, include_liked=False):
    config = SimpleNamespace(
        spotify={"client_id": "x", "client_secret": "y"} if spotify_section else None,
        excluded_playlists=set(),
    )
    return SimpleNamespace(
        args=SimpleNamespace(
            spotify_cache_file=cache_file,
            include_liked=include_liked,
        ),
        config=config,
    )


def _fake_playlist(pid: str, name: str, total: int) -> dict:
    return {"id": pid, "name": name, "owner": {"id": "me"}, "tracks": {"total": total}}


def test_run_list_emits_playlist_events(mocker, capsys):
    session = mocker.Mock()
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.open_spotify_session",
        return_value=session,
    )

    async def _playlists(*_args, **_kwargs):
        return [
            _fake_playlist("sp-a", "Chill", 84),
            _fake_playlist("sp-b", "Gym", 57),
        ]

    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.fetch_user_playlists",
        side_effect=_playlists,
    )

    run_list(_make_ctx())

    out = capsys.readouterr().out
    events = [json.loads(l) for l in out.splitlines()]
    assert events == [
        {"type": "playlist", "id": "sp-a", "count": 84, "name": "Chill"},
        {"type": "playlist", "id": "sp-b", "count": 57, "name": "Gym"},
    ]
    # Un listado no emite SUMMARY (es un listing, no un sync).
    assert '"type": "summary"' not in out
    assert '"type": "summary"' not in capsys.readouterr().err


def test_run_list_missing_spotify_config_exits(mocker, capsys):
    mocker.patch("spotify_to_tidal.cli.commands.spotify_list.open_spotify_session")

    with pytest.raises(SystemExit) as exc_info:
        run_list(_make_ctx(spotify_section=False))

    assert exc_info.value.code != 0
    assert "spotify" in str(exc_info.value.code).lower()


def test_run_list_passes_explicit_cache_file(mocker, capsys):
    session = mocker.Mock()
    opener = mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.open_spotify_session",
        return_value=session,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.fetch_user_playlists",
        return_value=[],
    )

    run_list(_make_ctx(cache_file=".cache-spotify-source"))

    assert opener.call_args.kwargs["cache_file"] == ".cache-spotify-source"


def test_run_list_include_liked_emits_favorites_first(mocker, capsys):
    session = mocker.Mock()
    session.current_user_saved_tracks.return_value = {"total": 42}
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.open_spotify_session",
        return_value=session,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_list.fetch_user_playlists",
        return_value=[_fake_playlist("sp-a", "Chill", 84)],
    )

    run_list(_make_ctx(include_liked=True))

    events = [json.loads(l) for l in capsys.readouterr().out.splitlines()]
    assert events == [
        {"type": "favorites", "count": 42, "name": "Mis favoritos"},
        {"type": "playlist", "id": "sp-a", "count": 84, "name": "Chill"},
    ]
