"""Tests for the ``--to-spotify-*`` CLI command (Tidal/YT → Spotify)."""

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.to_spotify_sync import run_to_spotify_sync


def _ctx(args):
    return SimpleNamespace(
        args=SimpleNamespace(
            to_spotify_source=args.get("source", "ytmusic"),
            to_spotify_playlist=args.get("playlist", "PL1"),
            to_spotify_liked=args.get("liked", False),
            to_spotify_target_name=args.get("target_name", "Destino"),
        ),
        config=SimpleNamespace(spotify={"username": "u", "client_id": "id"}),
        ytmusic_headers=".ytmusic_headers.json",
        ytmusic_user=None,
        ytmusic_client_id=None,
        ytmusic_client_secret=None,
    )


def _summary(capsys) -> dict:
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith('{"type": "summary"'))
    return json.loads(line)


def test_ytmusic_source_sync_emits_ok_summary(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_spotify_session",
        return_value="spotify-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.sync_to_spotify_wrapper",
        return_value={"total": 3, "matched": 2, "not_found": 1},
    )

    run_to_spotify_sync(_ctx({}))

    assert wrapper.call_args.args[0] == "ytmusic"
    assert wrapper.call_args.args[1] == "yt-session"
    assert wrapper.call_args.args[2] == "spotify-session"
    assert wrapper.call_args.args[3] == "PL1"
    summary = _summary(capsys)
    assert summary["status"] == "ok"
    assert summary["matched"] == 2


def test_tidal_liked_uses_favorites_sentinel(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_tidal_session",
        return_value="tidal-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_spotify_session",
        return_value="spotify-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.sync_to_spotify_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )

    run_to_spotify_sync(_ctx({"source": "tidal", "liked": True}))

    assert wrapper.call_args.args[3] == "Favorites / Tracks"


def test_ytmusic_liked_uses_lm_id(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_spotify_session",
        return_value="spotify-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.sync_to_spotify_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )

    run_to_spotify_sync(_ctx({"source": "ytmusic", "liked": True}))

    assert wrapper.call_args.args[3] == "LM"


def test_unknown_source_exits(mocker, capsys):
    mocker.patch("spotify_to_tidal.cli.commands.to_spotify_sync.sync_to_spotify_wrapper")
    with pytest.raises(SystemExit) as exc_info:
        run_to_spotify_sync(_ctx({"source": "mars"}))
    assert "debe ser" in str(exc_info.value.code)


def test_failure_emits_error_summary(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.open_ytmusic_session",
        side_effect=RuntimeError("boom"),
    )
    with pytest.raises(SystemExit):
        run_to_spotify_sync(_ctx({}))
    assert _summary(capsys)["status"] == "error"
