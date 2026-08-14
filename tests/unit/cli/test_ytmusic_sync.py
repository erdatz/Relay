"""Tests for the YouTube Music sync command (``run_analyze_or_sync``).

T-10: each CLI invocation (one YT playlist per job) emits exactly one
``SUMMARY <json>`` line on stderr with that playlist's own stats
(REQ-103 — the UI accumulates per job so progress never exceeds 100%).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.ytmusic_sync import run_analyze_or_sync
from spotify_to_tidal.config import AppConfig
from spotify_to_tidal.providers.ytmusic import LIKED_SONGS_ID


def _summary_lines(capsys) -> list[dict]:
    return _summary_lines_from(capsys.readouterr().out)


def _summary_lines_from(text: str) -> list[dict]:
    """Every NDJSON ``summary`` event in a captured stdout text."""
    return [
        json.loads(l)
        for l in text.splitlines()
        if l.startswith('{"type": "summary"')
    ]


def _make_ctx(
    analyze=None,
    sync=None,
    liked=False,
    dry=False,
    target_name=None,
    output_dir=".",
    config=None,
):
    return SimpleNamespace(
        args=SimpleNamespace(
            ytmusic_analyze=analyze,
            ytmusic_sync=sync,
            ytmusic_liked=liked,
            ytmusic_target_name=target_name,
            ytmusic_output_dir=output_dir,
            ytmusic_dry=dry,
        ),
        ytmusic_headers=None,
        ytmusic_user=None,
        ytmusic_client_id=None,
        ytmusic_client_secret=None,
        config=config if config is not None else AppConfig({}),
    )


def _patch_env(mocker):
    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.open_ytmusic_session",
        return_value=mocker.Mock(),
    )
    tidal_session = mocker.Mock()
    tidal_session.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.open_tidal_session",
        return_value=tidal_session,
    )
    return tidal_session


# --- sync path ---------------------------------------------------------------
def test_sync_job_emits_per_playlist_summary(mocker, capsys):
    """--ytmusic-sync reports the playlist's own stats as one SUMMARY line,
    while the legacy human-readable line stays on stdout."""
    sync_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        return_value=(
            [{"yt_id": "m1"}],
            [{"yt_id": "nf1"}],
            {"total": 50, "matched": 48, "not_found": 2, "duration_seconds": 1.5},
            SimpleNamespace(name="Dest Playlist"),
        ),
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(sync="PL123"))

    assert sync_mock.call_args.args[2] == "PL123"
    captured = capsys.readouterr()
    assert "Synced to Tidal playlist 'Dest Playlist'" in captured.err  # legacy kept
    summaries = _summary_lines_from(captured.out)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "ok"
    assert summaries[0]["matched"] == 48
    assert summaries[0]["total"] == 50
    assert summaries[0]["not_found"] == 2
    assert summaries[0]["rate"] >= 0
    assert summaries[0]["cancelled"] is False


def test_sync_job_streams_progress_lines(mocker, capsys):
    """The CLI wires the service's progress_callback to the PROGRESS stream
    contract so the desktop app can render live progress per playlist."""
    def _fake_sync(*args, **kwargs):
        cb = kwargs.get("progress_callback")
        if cb:
            cb(3, 10, {"yt_id": "x"})
            cb(10, 10, {"yt_id": "y"})
        return (
            [],
            [],
            {"total": 10, "matched": 9, "not_found": 1, "duration_seconds": 1.0},
            SimpleNamespace(name="Dest Playlist"),
        )

    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        side_effect=_fake_sync,
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(sync="PL123"))

    progress = [
        f"PROGRESS {e['matched']} {e['total']} {e['not_found']}"
        for e in (
            json.loads(l)
            for l in capsys.readouterr().out.splitlines()
            if l.startswith('{"type": "progress"')
        )
    ]
    assert progress == ["PROGRESS 3 10 0", "PROGRESS 10 10 0"]


def test_sync_job_with_target_name_passes_it_through(mocker, capsys):
    """--ytmusic-target-name reaches the wrapper and the summary stays one."""
    sync_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        return_value=(
            [],
            [],
            {"total": 0, "matched": 0, "not_found": 0, "duration_seconds": 0.1},
            SimpleNamespace(name="Chill2"),
        ),
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(sync="PL123", target_name="Chill2"))

    assert sync_mock.call_args.kwargs["target_playlist_name"] == "Chill2"
    assert len(_summary_lines(capsys)) == 1


def test_sync_job_builds_one_governor_from_ytmusic_tuning(mocker, capsys):
    governor = mocker.Mock()
    governor.snapshot.return_value = {
        "requests": 25,
        "rate_limited": 2,
        "current_rate": 2.5,
    }
    governor_cls = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.AdaptiveRequestGovernor",
        return_value=governor,
    )
    sync_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        return_value=(
            [],
            [],
            {"total": 0, "matched": 0, "not_found": 0, "duration_seconds": 0.1},
            SimpleNamespace(name="Dest"),
        ),
    )
    _patch_env(mocker)
    config = AppConfig(
        {
            "ytmusic": {
                "tidal_max_concurrency": 3,
                "tidal_rate_limit": 5.5,
            },
        }
    )

    run_analyze_or_sync(_make_ctx(sync="PL123", config=config))

    governor_cls.assert_called_once_with(max_concurrency=3, rate_limit=5.5)
    assert sync_mock.call_args.kwargs["request_governor"] is governor
    err = capsys.readouterr().err
    assert "Tidal request guard: 3 concurrent, 5.5 req/s" in err
    assert "Tidal request summary: 25 requests, 2 rate limits, final 2.5 req/s" in err


def test_failed_job_still_prints_request_guard_summary(mocker, capsys):
    governor = mocker.Mock()
    governor.snapshot.return_value = {
        "requests": 9,
        "rate_limited": 3,
        "current_rate": 1.0,
    }
    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.AdaptiveRequestGovernor",
        return_value=governor,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        side_effect=RuntimeError("Tidal unavailable"),
    )
    _patch_env(mocker)

    with pytest.raises(SystemExit):
        run_analyze_or_sync(_make_ctx(sync="PL123"))

    assert (
        "Tidal request summary: 9 requests, 3 rate limits, final 1 req/s"
        in capsys.readouterr().err
    )


# --- analyze path ------------------------------------------------------------
def test_analyze_job_emits_single_summary(mocker, capsys):
    """--ytmusic-analyze (dry-run) emits the same one-line contract (T1 pin)."""
    analyze_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.analyze_ytmusic_against_tidal",
        return_value=(
            [{"yt_id": "m1"}],
            [{"yt_id": "nf1"}, {"yt_id": "nf2"}, {"yt_id": "nf3"}],
            {"total": 213, "matched": 210, "not_found": 3, "duration_seconds": 9.2},
        ),
    )
    _patch_env(mocker)

    # G1/CLI-1: analyze nunca debe tocar el wrapper de sync (contrato pinned).
    sync_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper"
    )
    run_analyze_or_sync(_make_ctx(analyze="PL456"))

    assert analyze_mock.call_args.args[2] == "PL456"
    sync_mock.assert_not_called()   # G1/CLI-1: analyze nunca toca Tidal
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 210
    assert summaries[0]["total"] == 213
    assert summaries[0]["not_found"] == 3


def test_analyze_outage_emits_error_summary(mocker, capsys):
    mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.analyze_ytmusic_against_tidal",
        return_value=(
            [],
            [{"yt_id": "v1", "reason": "tidal-unavailable"}],
            {
                "total": 1,
                "matched": 0,
                "not_found": 1,
                "tidal_unavailable": 1,
                "duration_seconds": 1.0,
            },
        ),
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(analyze="PL456"))

    assert _summary_lines(capsys)[0]["status"] == "error"


def test_dry_run_forces_analyze_without_exports(mocker, capsys):
    """--ytmusic-dry with --ytmusic-analyze routes to analyze with
    output_dir="" (no exports)."""
    analyze_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.analyze_ytmusic_against_tidal",
        return_value=(
            [],
            [],
            {"total": 5, "matched": 5, "not_found": 0, "duration_seconds": 0.4},
        ),
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(analyze="PL456", dry=True))

    assert analyze_mock.call_args.kwargs["output_dir"] == ""
    assert len(_summary_lines(capsys)) == 1


# --- liked songs -------------------------------------------------------------
def test_liked_songs_job_uses_liked_id(mocker, capsys):
    """--ytmusic-liked resolves to the liked-songs sentinel id and emits one
    SUMMARY (triangulation: different id source, same contract)."""
    sync_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.sync_ytmusic_to_tidal_wrapper",
        return_value=(
            [{"yt_id": "m1"}],
            [],
            {"total": 1, "matched": 1, "not_found": 0, "duration_seconds": 0.2},
            SimpleNamespace(name="Me gusta"),
        ),
    )
    _patch_env(mocker)

    run_analyze_or_sync(_make_ctx(liked=True))

    assert sync_mock.call_args.args[2] == LIKED_SONGS_ID
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 1
    assert summaries[0]["total"] == 1


# --- regression guard --------------------------------------------------------
def test_missing_playlist_id_still_exits(capsys):
    """Existing fail-fast behavior is preserved: no playlist flag → exit."""
    with pytest.raises(SystemExit) as exc_info:
        run_analyze_or_sync(_make_ctx())
    assert exc_info.value.code != 0


def test_dry_run_with_sync_is_rejected(mocker, capsys):
    """--ytmusic-dry + --ytmusic-sync contradict the flag help: fail fast
    with a SUMMARY error instead of silently running a full sync."""
    import pytest as _pytest

    from spotify_to_tidal.cli.commands.ytmusic_sync import run_analyze_or_sync

    ctx = mocker.Mock()
    ctx.args = mocker.Mock(
        ytmusic_dry=True,
        ytmusic_sync="pl1",
        ytmusic_analyze=None,
        ytmusic_liked=False,
        ytmusic_target_name=None,
        ytmusic_output_dir=None,
    )
    open_mock = mocker.patch(
        "spotify_to_tidal.cli.commands.ytmusic_sync.open_ytmusic_session"
    )

    with _pytest.raises(SystemExit):
        run_analyze_or_sync(ctx)
    open_mock.assert_not_called()
    captured = capsys.readouterr()
    assert "cannot be combined" in captured.err
    assert '"type": "summary"' in captured.out
    assert '"status": "error"' in captured.out
