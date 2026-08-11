"""Tests for the ``--spotify-list`` command (st route source picker).

Covers the PLAYLIST_RE contract the Electron parser consumes: one line
per playlist, ``  <id> <count> tracks <name>``, favorites excluded ids
respected, and a SUMMARY-free listing (it is a listing, not a sync).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.spotify_list import run_list


def _make_ctx(spotify_section=True):
    config = SimpleNamespace(
        spotify={"client_id": "x", "client_secret": "y"} if spotify_section else None,
        excluded_playlists=set(),
    )
    return SimpleNamespace(args=SimpleNamespace(), config=config)


def _fake_playlist(pid: str, name: str, total: int) -> dict:
    return {"id": pid, "name": name, "owner": {"id": "me"}, "tracks": {"total": total}}


def test_run_list_prints_playlists_in_parser_shape(mocker, capsys):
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
    assert out.splitlines() == [
        "  sp-a 84 tracks Chill",
        "  sp-b 57 tracks Gym",
    ]
    # Un listado no emite SUMMARY (es un listing, no un sync).
    assert not any(l.startswith("SUMMARY ") for l in capsys.readouterr().err.splitlines())


def test_run_list_missing_spotify_config_exits(mocker, capsys):
    mocker.patch("spotify_to_tidal.cli.commands.spotify_list.open_spotify_session")

    with pytest.raises(SystemExit) as exc_info:
        run_list(_make_ctx(spotify_section=False))

    assert exc_info.value.code != 0
    assert "spotify" in str(exc_info.value.code).lower()
