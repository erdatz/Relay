"""Tests for the ``--tidal-list-playlists`` command.

The command lists the favorites pseudo-playlist first and then every user
playlist, one NDJSON event per line on stdout (``type=favorites`` then
``type=playlist``). It fails fast on a missing session file and exits
non-zero on login/listing errors.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.tidal_list import run_list


def _make_ctx(session_file: str = ".session_source.yml"):
    return SimpleNamespace(
        args=SimpleNamespace(tidal_list_session_file=session_file)
    )


def _fake_playlist(pid: str, name: str, num_tracks: int):
    return SimpleNamespace(id=pid, name=name, num_tracks=num_tracks)


def _fake_session(mocker):
    session = mocker.Mock()
    session.check_login.return_value = True
    session.user.favorites = mocker.Mock()
    return session


async def _favorites_3(*_args, **_kwargs):
    return [object(), object(), object()]


async def _playlists(*_args, **_kwargs):
    return [
        _fake_playlist("abc-123", "Chill", 42),
        _fake_playlist("def-456", "Gym", 7),
    ]


def test_run_list_happy_path(mocker, capsys, monkeypatch, tmp_path):
    """Favorites event first, then every playlist, as NDJSON."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".session_source.yml").write_text("session: ok")
    session = _fake_session(mocker)
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session",
        return_value=session,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.get_all_favorites",
        side_effect=_favorites_3,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.get_all_playlists",
        side_effect=_playlists,
    )

    run_list(_make_ctx())

    out = capsys.readouterr().out
    events = [json.loads(l) for l in out.splitlines()]
    assert events == [
        {"type": "favorites", "count": 3, "name": "Mis favoritos"},
        {"type": "playlist", "id": "abc-123", "count": 42, "name": "Chill"},
        {"type": "playlist", "id": "def-456", "count": 7, "name": "Gym"},
    ]
    # The listing must not emit a SUMMARY event (it is a listing, not a copy).
    assert '"type": "summary"' not in out
    assert '"type": "summary"' not in capsys.readouterr().err


def test_run_list_guards_negative_num_tracks(mocker, capsys, monkeypatch, tmp_path):
    """num_tracks < 0 (unknown count) is printed as 0, never negative."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".session_source.yml").write_text("session: ok")
    session = _fake_session(mocker)
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session",
        return_value=session,
    )

    async def _favorites_empty(*_args, **_kwargs):
        return []

    async def _playlists_with_unknown_count(*_args, **_kwargs):
        return [_fake_playlist("neg-1", "Odd", -1)]

    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.get_all_favorites",
        side_effect=_favorites_empty,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.get_all_playlists",
        side_effect=_playlists_with_unknown_count,
    )

    run_list(_make_ctx())

    out = capsys.readouterr().out
    events = [json.loads(l) for l in out.splitlines()]
    assert events == [
        {"type": "favorites", "count": 0, "name": "Mis favoritos"},
        {"type": "playlist", "id": "neg-1", "count": 0, "name": "Odd"},
    ]


    def test_run_list_guards_none_num_tracks(mocker, capsys, monkeypatch, tmp_path):
        """num_tracks None (unset count) is printed as 0, never a TypeError."""
        monkeypatch.chdir(tmp_path)
        (tmp_path / ".session_source.yml").write_text("session: ok")
        session = _fake_session(mocker)
        mocker.patch(
            "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session",
            return_value=session,
        )

        async def _favorites_empty(*_args, **_kwargs):
            return []

        async def _playlists_with_none_count(*_args, **_kwargs):
            return [_fake_playlist("none-1", "Odd", None)]

        mocker.patch(
            "spotify_to_tidal.cli.commands.tidal_list.get_all_favorites",
            side_effect=_favorites_empty,
        )
        mocker.patch(
            "spotify_to_tidal.cli.commands.tidal_list.get_all_playlists",
            side_effect=_playlists_with_none_count,
        )

        run_list(_make_ctx())

        out = capsys.readouterr().out
        events = [json.loads(l) for l in out.splitlines()]
        assert events == [
            {"type": "favorites", "count": 0, "name": "Mis favoritos"},
            {"type": "playlist", "id": "none-1", "count": 0, "name": "Odd"},
        ]


def test_missing_session_file_fails_fast(mocker, capsys, monkeypatch, tmp_path):
    """Absent session file → stderr message + exit 1, no session work."""
    monkeypatch.chdir(tmp_path)
    open_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session"
    )

    with pytest.raises(SystemExit) as exc_info:
        run_list(_make_ctx(".session_source.yml"))

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "Missing Tidal session file: .session_source.yml" in err
    open_mock.assert_not_called()


def test_check_login_failure_exits_nonzero(mocker, capsys, monkeypatch, tmp_path):
    """Session present but not logged in → non-zero exit with stderr message."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".session_source.yml").write_text("session: ok")
    session = mocker.Mock()
    session.check_login.return_value = False
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session",
        return_value=session,
    )

    with pytest.raises(SystemExit) as exc_info:
        run_list(_make_ctx())

    assert exc_info.value.code != 0
    assert "Could not connect to Tidal" in str(exc_info.value.code)


def test_provider_error_prints_stderr_and_exits_nonzero(
    mocker, capsys, monkeypatch, tmp_path
):
    """A listing failure becomes a stderr error + non-zero exit (no hang)."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".session_source.yml").write_text("session: ok")
    session = _fake_session(mocker)
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.open_tidal_session",
        return_value=session,
    )

    async def _boom(*_args, **_kwargs):
        raise RuntimeError("Tidal API exploded")

    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_list.get_all_favorites",
        side_effect=_boom,
    )

    with pytest.raises(SystemExit) as exc_info:
        run_list(_make_ctx())

    assert exc_info.value.code != 0
    assert "Tidal API exploded" in str(exc_info.value.code)
    # Summary-style error follows the tidal_copy convention on stdout.
    assert '"status": "error"' in capsys.readouterr().out
