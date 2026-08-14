"""Tests for the ``--spotify-copy-playlist`` CLI command."""

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.spotify_copy import run_spotify_copy


def _ctx(args):
    return SimpleNamespace(
        args=SimpleNamespace(
            spotify_copy_playlist=args.get("playlist", "Liked Songs"),
            spotify_copy_source_file=args.get("source_file", ".cache-spotify-source"),
            spotify_copy_target_file=args.get("target_file", ".cache-spotify-target"),
            spotify_copy_target_name=args.get("target_name", "Copia"),
            spotify_copy_target_existing=args.get("target_existing", None),
        ),
        config=SimpleNamespace(spotify={"username": "u", "client_id": "id"}),
    )


def _summary(capsys) -> dict:
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith('{"type": "summary"'))
    return json.loads(line)


def test_copy_success_emits_ok_summary(mocker, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for f in (".cache-spotify-source", ".cache-spotify-target"):
        (tmp_path / f).write_text("{}")
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.open_spotify_session",
        side_effect=["source-session", "target-session"],
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.copy_spotify_playlist_between_accounts_wrapper",
        return_value={
            "matched": 5, "total": 5, "not_found": 0, "cancelled": False,
            "skipped": 0, "source_total": 5, "failed": [],
        },
    )

    run_spotify_copy(_ctx({}))

    assert wrapper.call_args.args[0] == "source-session"
    assert wrapper.call_args.args[1] == "target-session"
    assert wrapper.call_args.args[2] == "Liked Songs"
    assert wrapper.call_args.kwargs["target_mode"] == "new"
    assert wrapper.call_args.kwargs["target_name"] == "Copia"
    summary = _summary(capsys)
    assert summary["status"] == "ok"
    assert summary["matched"] == 5


def test_existing_target_mode_passes_target_id(mocker, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".cache-spotify-source").write_text("{}")
    (tmp_path / ".cache-spotify-target").write_text("{}")
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.open_spotify_session",
        side_effect=["s", "t"],
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.copy_spotify_playlist_between_accounts_wrapper",
        return_value={
            "matched": 0, "total": 0, "not_found": 0, "cancelled": False,
            "skipped": 3, "source_total": 3, "failed": [],
        },
    )

    run_spotify_copy(_ctx({"target_existing": "pl-123"}))

    assert wrapper.call_args.kwargs["target_mode"] == "existing"
    assert wrapper.call_args.kwargs["target_id"] == "pl-123"


def test_missing_session_file_fails_fast(mocker, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    mocker.patch("spotify_to_tidal.cli.commands.spotify_copy.open_spotify_session")

    with pytest.raises(SystemExit):
        run_spotify_copy(_ctx({}))

    captured = capsys.readouterr()
    assert "Missing Spotify session file: .cache-spotify-source" in captured.err
    summary_line = next(
        l for l in captured.out.splitlines() if l.startswith('{"type": "summary"')
    )
    assert json.loads(summary_line)["status"] == "error"


def test_service_failure_emits_error_summary(mocker, capsys, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".cache-spotify-source").write_text("{}")
    (tmp_path / ".cache-spotify-target").write_text("{}")
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.open_spotify_session",
        side_effect=["s", "t"],
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_copy.copy_spotify_playlist_between_accounts_wrapper",
        side_effect=RuntimeError("boom"),
    )

    with pytest.raises(SystemExit):
        run_spotify_copy(_ctx({}))

    assert _summary(capsys)["status"] == "error"
