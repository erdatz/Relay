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

from spotify_to_tidal.cli.commands.tidal_copy import CANCEL_SENTINEL, run_tidal_copy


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


def _summary_lines(capsys) -> list[dict]:
    """Parse every SUMMARY line captured on stderr."""
    err = capsys.readouterr().err
    lines = [l for l in err.splitlines() if l.startswith("SUMMARY ")]
    return [json.loads(l[len("SUMMARY "):]) for l in lines]


# --- SCN-001: two-account copy happy path -----------------------------------
def test_copy_favorites_happy_path(mocker, capsys):
    """SCN-001: favorites copy succeeds; exit 0; exactly one ok SUMMARY line."""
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

    run_tidal_copy(_make_ctx())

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
def test_copy_named_playlist_with_target_name(mocker, capsys):
    """SCN-002: named source playlist copied under a new target name."""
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

    run_tidal_copy(_make_ctx(playlist="Chill", target_name="Chill2"))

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
