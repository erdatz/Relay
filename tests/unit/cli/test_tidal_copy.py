"""Tests for the ``--tidal-copy-playlist`` command (two-account Tidal copy).

Covers SCN-001 (favorites happy path), SCN-002 (named playlist + target
name), SCN-003 (missing session file fails fast), SCN-004 (``.cancel``
sentinel → status=cancelled with partial stats) and the error summary
(missing source playlist → status=error).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.tidal_copy import (
    CANCEL_SENTINEL,
    cancel_requested,
    run_tidal_copy,
)
from spotify_to_tidal.services.tidal_copy_service import FAVORITES_SENTINEL


def _make_ctx(
    playlist: str = "Favorites",
    target_name: str | None = None,
    source_file: str = ".session_source.yml",
    target_file: str = ".session_target.yml",
):
    return SimpleNamespace(
        args=SimpleNamespace(
            tidal_copy_playlist=playlist,
            tidal_copy_target_name=target_name,
            tidal_copy_source_file=source_file,
            tidal_copy_target_file=target_file,
        )
    )


def _session_files(tmp_path) -> tuple[str, str]:
    """Create the two session files and return their paths."""
    source_file = str(tmp_path / "source.yml")
    target_file = str(tmp_path / "target.yml")
    for path in (source_file, target_file):
        with open(path, "w") as fh:
            fh.write("session: ok")
    return source_file, target_file


def _summary_lines(capsys) -> list[dict]:
    """Parse every NDJSON ``summary`` event captured on stdout."""
    out = capsys.readouterr().out
    return [
        json.loads(l)
        for l in out.splitlines()
        if l.startswith('{"type": "summary"')
    ]


# --- SCN-001: two-account copy happy path -----------------------------------
def test_copy_favorites_happy_path(mocker, capsys, monkeypatch, tmp_path):
    """SCN-001: favorites copy succeeds; exit 0; exactly one ok SUMMARY line."""
    monkeypatch.chdir(tmp_path)
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mock_wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 60, "total": 60, "not_found": 0, "cancelled": False},
    )

    run_tidal_copy(_make_ctx(source_file=source_file, target_file=target_file))

    mock_wrapper.assert_called_once()
    assert mock_wrapper.call_args.args[0] is source
    assert mock_wrapper.call_args.args[1] is target
    assert mock_wrapper.call_args.args[2] == "Favorites"
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "ok"
    assert summaries[0]["matched"] == 60
    assert summaries[0]["total"] == 60
    assert summaries[0]["not_found"] == 0
    assert summaries[0]["cancelled"] is False
    assert summaries[0]["rate"] >= 0


# --- SCN-002: named playlist + target name ----------------------------------
def test_copy_named_playlist_with_target_name(mocker, capsys, monkeypatch, tmp_path):
    """SCN-002: named source playlist copied under a new target name."""
    monkeypatch.chdir(tmp_path)
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mock_wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 12, "total": 12, "not_found": 0, "cancelled": False},
    )

    run_tidal_copy(
        _make_ctx(playlist="Chill", target_name="Chill2",
                  source_file=source_file, target_file=target_file)
    )

    mock_wrapper.assert_called_once()
    args, kwargs = mock_wrapper.call_args
    assert args[0] is source
    assert args[1] is target
    assert args[2] == "Chill"
    assert args[3] == "Chill2"
    # The command must hand the service a live sentinel callback (D3).
    assert callable(kwargs.get("cancel_check"))
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "ok"
    assert summaries[0]["matched"] == 12


# --- SCN-002b: "My Collection" normaliza al sentinel de favoritos ---------
def test_source_my_collection_normalized_to_favorites_sentinel(
    mocker, capsys, monkeypatch, tmp_path
):
    """Tidal's default personal playlist ("My Collection") is the favorites
    pseudo-playlist: the CLI must pass the sentinel, not the label."""
    monkeypatch.chdir(tmp_path)
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mock_wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 0, "total": 0, "not_found": 0, "cancelled": False},
    )

    run_tidal_copy(
        _make_ctx(playlist="My Collection", source_file=source_file, target_file=target_file)
    )

    assert mock_wrapper.call_args.args[2] == FAVORITES_SENTINEL
    assert mock_wrapper.call_args.args[3] is None  # target name untouched


def test_target_my_collection_normalized_to_favorites_sentinel(
    mocker, capsys, monkeypatch, tmp_path
):
    """Triangulation: "Mi colección" as target name becomes the sentinel too,
    so the service adds tracks into the target account's favorites."""
    monkeypatch.chdir(tmp_path)
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mock_wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 0, "total": 0, "not_found": 0, "cancelled": False},
    )

    run_tidal_copy(
        _make_ctx(playlist="Chill", target_name="Mi colección",
                  source_file=source_file, target_file=target_file)
    )

    assert mock_wrapper.call_args.args[2] == "Chill"
    assert mock_wrapper.call_args.args[3] == FAVORITES_SENTINEL


# --- SCN-003: missing session file fails fast --------------------------------
def test_missing_target_session_file_fails_fast(mocker, capsys, monkeypatch, tmp_path):
    """SCN-003: absent target session file → SUMMARY error naming the file,
    no OAuth flow (no hang)."""
    monkeypatch.chdir(tmp_path)
    open_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session"
    )
    (tmp_path / "source.yml").write_text("session: ok")  # only target missing
    missing = str(tmp_path / "target.yml")

    with pytest.raises(SystemExit) as exc_info:
        run_tidal_copy(
            _make_ctx(
                source_file=str(tmp_path / "source.yml"),
                target_file=missing,
            )
        )

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "target.yml" in captured.err
    assert '"type": "summary"' in captured.out
    assert '"status": "error"' in captured.out
    open_mock.assert_not_called()  # fail-fast before any session/OAuth work


def test_missing_source_session_file_fails_fast(mocker, capsys, monkeypatch, tmp_path):
    """SCN-003 (mirror): the source file is checked first, before the target."""
    monkeypatch.chdir(tmp_path)
    open_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session"
    )
    (tmp_path / "target.yml").write_text("session: ok")  # only source missing

    with pytest.raises(SystemExit) as exc_info:
        run_tidal_copy(
            _make_ctx(
                source_file=str(tmp_path / "source.yml"),
                target_file=str(tmp_path / "target.yml"),
            )
        )

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "source.yml" in captured.err
    assert '"type": "summary"' in captured.out
    assert '"status": "error"' in captured.out
    open_mock.assert_not_called()


# --- .cancel sentinel --------------------------------------------------------
def test_cancel_sentinel_flag_reflects_file(monkeypatch, tmp_path):
    """The sentinel callback reports the ``.cancel`` file in the cwd."""
    monkeypatch.chdir(tmp_path)
    assert cancel_requested() is False
    (tmp_path / CANCEL_SENTINEL).write_text("")
    assert cancel_requested() is True


def test_cancel_sentinel_yields_cancelled_summary(mocker, capsys, monkeypatch, tmp_path):
    """SCN-004: ``.cancel`` present → clean exit, status=cancelled with partial
    stats, sentinel deleted, exactly one SUMMARY line."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / CANCEL_SENTINEL).write_text("")
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 40, "total": 100, "not_found": 5, "cancelled": True},
    )

    run_tidal_copy(
        _make_ctx(source_file=source_file, target_file=target_file)
    )  # no SystemExit → exit 0

    assert not (tmp_path / CANCEL_SENTINEL).exists()  # sentinel cleaned up
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "cancelled"
    assert summaries[0]["cancelled"] is True
    assert summaries[0]["matched"] == 40
    assert summaries[0]["total"] == 100
    assert summaries[0]["not_found"] == 5


# --- error summary (missing source playlist) --------------------------------
def test_missing_source_playlist_emits_error_summary(mocker, capsys, monkeypatch, tmp_path):
    """A ValueError from the copy service becomes one error SUMMARY + exit 1."""
    monkeypatch.chdir(tmp_path)
    source_file, target_file = _session_files(tmp_path)
    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        side_effect=ValueError("Source playlist 'Ghost' not found"),
    )

    with pytest.raises(SystemExit) as exc_info:
        run_tidal_copy(
            _make_ctx(playlist="Ghost", source_file=source_file, target_file=target_file)
        )

    assert exc_info.value.code != 0
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "error"
    assert summaries[0]["matched"] == 0
    assert summaries[0]["total"] == 0
    assert summaries[0]["cancelled"] is False

# --- Session policy: the fail-fast must respect RELAY_SESSION_DIR -----------
def test_session_files_inside_relay_session_dir_pass_fail_fast(
    mocker, capsys, monkeypatch, tmp_path
):
    """The Electron app writes sessions into RELAY_SESSION_DIR; the fail-fast
    check must resolve relative paths the same way open_tidal_session does,
    otherwise every in-app Tidal→Tidal copy exits 'Missing Tidal session file'."""
    session_dir = tmp_path / "sessions"
    session_dir.mkdir()
    (session_dir / ".session_source.yml").write_text("session: ok")
    (session_dir / ".session_target.yml").write_text("session: ok")
    monkeypatch.setenv("RELAY_SESSION_DIR", str(session_dir))

    source = mocker.Mock()
    target = mocker.Mock()
    source.check_login.return_value = True
    target.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.open_tidal_session",
        side_effect=[source, target],
    )
    mock_wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.copy_tidal_playlist_between_accounts_wrapper",
        return_value={"matched": 5, "total": 5, "not_found": 0, "cancelled": False},
    )

    run_tidal_copy(_make_ctx(source_file=".session_source.yml", target_file=".session_target.yml"))

    assert mock_wrapper.call_count == 1
    err = capsys.readouterr().err
    assert "Missing Tidal session file" not in err
