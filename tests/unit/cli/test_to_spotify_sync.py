"""Tests for the ``--to-spotify-*`` CLI command (Tidal/YT → Spotify)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.to_spotify_sync import run_to_spotify_sync
from spotify_to_tidal.domain.matching.v2 import TrackIdentity
from spotify_to_tidal.services.matcher_activation import V2MatchAuthority
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparison,
    ShadowComparisonCollector,
    ShadowMatchRunner,
)


def _comparison(source, legacy_status, legacy_id, v2_status, v2_id, disagreement):
    from spotify_to_tidal.domain.matching.v2 import MatchDecision

    return ShadowComparison(
        source_provider=source.provider,
        source_id=source.native_id,
        target_provider="spotify",
        legacy_status=legacy_status,
        legacy_target_id=legacy_id,
        v2_status=v2_status,
        v2_target_id=v2_id,
        disagreement=disagreement,
        decision=MatchDecision(v2_status, None),
        source_track=source,
    )


def _ctx(args):
    return SimpleNamespace(
        args=SimpleNamespace(
            to_spotify_source=args.get("source", "ytmusic"),
            to_spotify_playlist=args.get("playlist", "PL1"),
            to_spotify_liked=args.get("liked", False),
            to_spotify_target_name=args.get("target_name", "Destino"),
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


def test_legacy_mode_passes_no_runner(mocker, capsys):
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

    run_to_spotify_sync(_ctx({}))

    assert wrapper.call_args.kwargs.get("shadow_runner") is None
    assert wrapper.call_args.kwargs.get("authority") is None
    assert wrapper.call_args.kwargs.get("match_cache") is not None


def test_shadow_mode_builds_shadow_runner(mocker, capsys):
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
    runner = ShadowMatchRunner(mocker.Mock(), ShadowComparisonCollector())
    build = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.build_destination_matcher",
        return_value=runner,
    )

    run_to_spotify_sync(_ctx({"source": "ytmusic", "matching_mode": "shadow"}))

    build.assert_called_once()
    assert build.call_args.kwargs["mode"] == "shadow"
    assert wrapper.call_args.kwargs["shadow_runner"] is runner


def test_v2_mode_builds_authority(mocker, capsys):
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
    authority = V2MatchAuthority(mocker.Mock())
    build = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.build_destination_matcher",
        return_value=authority,
    )

    run_to_spotify_sync(_ctx({"source": "tidal", "matching_mode": "v2"}))

    assert build.call_args.kwargs["mode"] == "v2"
    assert build.call_args.kwargs["cache"] is not None
    assert wrapper.call_args.kwargs["authority"] is authority


def test_legacy_mode_does_not_open_v2_cache(mocker, capsys):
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
    build = mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.build_destination_matcher"
    )

    run_to_spotify_sync(_ctx({}))

    assert build.call_args.kwargs["cache"] is None
    assert wrapper.call_args.kwargs["authority"] is None
    assert wrapper.call_args.kwargs["shadow_runner"] is None


def test_shadow_mode_exports_collected_comparisons_as_ndjson(mocker, capsys, tmp_path):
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
        return_value={"total": 1, "matched": 1, "not_found": 0},
    )
    collector = ShadowComparisonCollector()
    source = TrackIdentity(
        provider="ytmusic",
        native_id="v1",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    collector.record(
        _comparison(source, "not_found", None, "matched", "sp1", "legacy_not_found_v2_match")
    )
    runner = ShadowMatchRunner(mocker.Mock(), collector)
    mocker.patch(
        "spotify_to_tidal.cli.commands.to_spotify_sync.build_destination_matcher",
        return_value=runner,
    )

    run_to_spotify_sync(_ctx({"source": "ytmusic", "matching_mode": "shadow"}))

    export = tmp_path  # file lands in cwd; assert content via the runner export call
    assert export is not None
    written = Path("shadow-ytmusic_to_spotify.ndjson")
    try:
        assert written.exists()
        lines = written.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        assert '"source_id": "v1"' in lines[0]
    finally:
        written.unlink(missing_ok=True)
