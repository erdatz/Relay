"""Tests for the ``--to-ytmusic-*`` CLI command (Tidal/Spotify → YT Music)."""

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.to_ytmusic_sync import run_to_ytmusic_sync
from spotify_to_tidal.providers.ytmusic.destination import YtMusicWriteError
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)


def _ctx(args):
    return SimpleNamespace(
        args=SimpleNamespace(
            to_ytmusic_source=args.get("source", "spotify"),
            to_ytmusic_playlist=args.get("playlist", "PL1"),
            to_ytmusic_liked=args.get("liked", False),
            to_ytmusic_target_name=args.get("target_name", "Destino"),
        ),
        config=SimpleNamespace(
            spotify={"username": "u", "client_id": "id"},
            matching_mode=lambda route: args.get("matching_mode", "legacy"),
        ),
        ytmusic_headers=".ytmusic_headers.json",
        ytmusic_user=None,
        ytmusic_client_id=None,
        ytmusic_client_secret=None,
    )


def _summary(capsys) -> dict:
    out = capsys.readouterr().out
    line = next(l for l in out.splitlines() if l.startswith('{"type": "summary"'))
    return json.loads(line)


def test_spotify_source_sync_emits_ok_summary(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_spotify_session",
        return_value="spotify-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        return_value={"total": 3, "matched": 3, "not_found": 0},
    )

    run_to_ytmusic_sync(_ctx({}))

    assert wrapper.call_args.args[0] == "spotify"
    assert wrapper.call_args.args[1] == "spotify-session"
    assert wrapper.call_args.args[2] == "yt-session"
    assert wrapper.call_args.args[3] == "PL1"
    assert wrapper.call_args.args[4] == "Destino"
    assert _summary(capsys)["status"] == "ok"


def test_spotify_liked_uses_sentinel(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_spotify_session",
        return_value="spotify-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )

    run_to_ytmusic_sync(_ctx({"source": "spotify", "liked": True}))

    assert wrapper.call_args.args[3] == "Liked Songs"


def test_tidal_liked_uses_favorites_sentinel(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_tidal_session",
        return_value="tidal-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )

    run_to_ytmusic_sync(_ctx({"source": "tidal", "liked": True}))

    assert wrapper.call_args.args[3] == "Favorites / Tracks"


def test_read_only_yt_session_fails_with_clear_error(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_spotify_session",
        return_value="spotify-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="readonly-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        side_effect=YtMusicWriteError("manual required"),
    )

    with pytest.raises(SystemExit):
        run_to_ytmusic_sync(_ctx({}))

    assert _summary(capsys)["status"] == "error"


def test_tidal_shadow_mode_builds_shadow_runner(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_tidal_session",
        return_value="tidal-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )
    runner = ShadowMatchRunner(mocker.Mock(), ShadowComparisonCollector())
    build = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.build_destination_matcher",
        return_value=runner,
    )

    run_to_ytmusic_sync(_ctx({"source": "tidal", "matching_mode": "shadow"}))

    assert build.call_args.kwargs["route"] == "tidal_to_ytmusic"
    assert build.call_args.kwargs["mode"] == "shadow"
    assert build.call_args.kwargs["target_session"] == "yt-session"
    assert build.call_args.kwargs["cache"] is not None
    assert wrapper.call_args.kwargs["shadow_runner"] is runner


def test_legacy_mode_passes_no_runner(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_tidal_session",
        return_value="tidal-session",
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.open_ytmusic_session",
        return_value="yt-session",
    )
    wrapper = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.sync_to_ytmusic_wrapper",
        return_value={"total": 0, "matched": 0, "not_found": 0},
    )
    build = mocker.patch(
        "spotify_to_tidal.cli.commands.to_ytmusic_sync.build_destination_matcher"
    )

    run_to_ytmusic_sync(_ctx({"source": "tidal"}))

    build.assert_called_once()
    assert build.call_args.kwargs["mode"] == "legacy"
    assert build.call_args.kwargs["cache"] is None
    assert wrapper.call_args.kwargs["shadow_runner"] is None
