"""Tests for the Spotify sync command (``run_spotify_sync``).

T-09: the command emits exactly one NDJSON ``summary`` event on stdout
with the stats aggregated from the service wrappers (REQ-102 — the UI
kills the "—" / zero-stats display bug by consuming this event; the shell
re-emits it as the legacy ``SUMMARY`` line for the renderer).
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.spotify_sync import run_spotify_sync


def _summary_lines(capsys) -> list[dict]:
    """Every NDJSON ``summary`` event captured on stdout."""
    out = capsys.readouterr().out
    return [
        json.loads(l)
        for l in out.splitlines()
        if l.startswith('{"type": "summary"')
    ]


def _make_ctx(
    uri=None,
    sync_favorites=None,
    sync_playlists=None,
    sync_favorites_default=False,
    spotify_section=True,
    spotify_playlists=None,
):
    config = SimpleNamespace(
        spotify={"client_id": "x", "client_secret": "y"} if spotify_section else None,
        sync_playlists=sync_playlists or [],
        sync_favorites_default=sync_favorites_default,
    )
    return SimpleNamespace(
        args=SimpleNamespace(
            uri=uri,
            sync_favorites=sync_favorites,
            spotify_playlists=spotify_playlists,
        ),
        config=config,
    )


def _patch_env(
    mocker,
    playlists_wrapper_stats,
    favorites_wrapper_stats=None,
    user_playlist_mappings=None,
    config_playlists=None,
):
    """Patch every collaborator of ``run_spotify_sync``; returns the mocked
    ``spotify_session`` plus the two wrapper mocks for call assertions."""
    spotify_session = mocker.Mock()
    spotify_session.playlist.return_value = {"name": "Test PL", "id": "abc"}
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_sync.open_spotify_session",
        return_value=spotify_session,
    )
    tidal_session = mocker.Mock()
    tidal_session.check_login.return_value = True
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_sync.open_tidal_session",
        return_value=tidal_session,
    )
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_sync.get_tidal_playlists_by_name",
        return_value={},
    )
    playlists_mock = mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.sync_playlists_wrapper",
        return_value=playlists_wrapper_stats,
    )
    favorites_mock = mocker.patch(
        "spotify_to_tidal.services.spotify_sync_service.sync_favorites_wrapper",
        return_value=favorites_wrapper_stats
        or {"total": 0, "matched": 0, "not_found": 0},
    )
    if user_playlist_mappings is not None:
        mocker.patch(
            "spotify_to_tidal.services.spotify_sync_service.get_user_playlist_mappings",
            return_value=user_playlist_mappings,
        )
    if config_playlists is not None:
        mocker.patch(
            "spotify_to_tidal.services.spotify_sync_service.get_playlists_from_config",
            return_value=config_playlists,
        )
    return spotify_session, {"playlists": playlists_mock, "favorites": favorites_mock}


# --- --sync-favorites only ----------------------------------------------------
def test_favorites_mode_emits_single_summary(mocker, capsys):
    """--sync-favorites runs only the favorites wrapper and reports its stats."""
    _, mocks = _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 0, "matched": 0, "not_found": 0},
        favorites_wrapper_stats={"total": 128, "matched": 124, "not_found": 4},
    )

    run_spotify_sync(_make_ctx(sync_favorites=True))

    mocks["playlists"].assert_not_called()
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["status"] == "ok"
    assert summaries[0]["matched"] == 124
    assert summaries[0]["total"] == 128
    assert summaries[0]["not_found"] == 4
    assert summaries[0]["rate"] >= 0
    assert summaries[0]["cancelled"] is False


# --- --uri mode ---------------------------------------------------------------
def test_uri_mode_emits_single_summary(mocker, capsys):
    """A --uri playlist run reports that playlist's stats, no favorites."""
    _, mocks = _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 10, "matched": 9, "not_found": 1},
    )

    run_spotify_sync(_make_ctx(uri="spotify:playlist:abc"))

    mocks["favorites"].assert_not_called()
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 9
    assert summaries[0]["total"] == 10
    assert summaries[0]["not_found"] == 1


def test_uri_mode_plus_favorites_aggregates(mocker, capsys):
    """--uri with --sync-favorites aggregates both wrappers into one line."""
    _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 10, "matched": 9, "not_found": 1},
        favorites_wrapper_stats={"total": 128, "matched": 124, "not_found": 4},
    )

    run_spotify_sync(_make_ctx(uri="spotify:playlist:abc", sync_favorites=True))

    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 133
    assert summaries[0]["total"] == 138
    assert summaries[0]["not_found"] == 5


# --- default "all" mode (the UI's plain sync:start st) ------------------------
def test_default_mode_syncs_playlists_and_favorites(mocker, capsys):
    """No flags + sync_favorites_default → both wrappers run, one summary."""
    _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 60, "matched": 58, "not_found": 2},
        favorites_wrapper_stats={"total": 128, "matched": 124, "not_found": 4},
        user_playlist_mappings=[({"name": "A"}, None)],
    )

    run_spotify_sync(_make_ctx(sync_favorites_default=True))

    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 182
    assert summaries[0]["total"] == 188
    assert summaries[0]["not_found"] == 6


# --- config-driven sync_playlists --------------------------------------------
def test_config_playlists_mode_uses_mapped_pairs(mocker, capsys):
    """config.sync_playlists drives the sync; the mapped pairs are passed to
    the playlists wrapper and the summary reports the mapped stats."""
    _, mocks = _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 30, "matched": 30, "not_found": 0},
        config_playlists=[({"name": "Mapped"}, SimpleNamespace(name="Mapped"))],
    )

    run_spotify_sync(
        _make_ctx(sync_playlists=[{"spotify_id": "s1", "tidal_id": "t1"}])
    )

    pairs = mocks["playlists"].call_args.args[2]
    assert [p[0]["name"] for p in pairs] == ["Mapped"]
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 30
    assert summaries[0]["total"] == 30


# --- missing config (regression guard) ---------------------------------------
def test_missing_spotify_config_still_exits(capsys):
    """Existing fail-fast behavior is preserved: no config → SystemExit."""
    with pytest.raises(SystemExit) as exc_info:
        run_spotify_sync(_make_ctx(spotify_section=False))
    assert exc_info.value.code != 0


# --- error contract --------------------------------------------------------
def test_run_spotify_sync_emits_summary_error_on_failure(mocker, capsys):
    """A crash mid-sync must still emit the SUMMARY error contract."""
    mocker.patch(
        "spotify_to_tidal.cli.commands.spotify_sync.open_spotify_session",
        side_effect=RuntimeError("boom"),
    )
    ctx = mocker.Mock()
    ctx.args = mocker.Mock(uri=None, sync_favorites=False)
    ctx.config = mocker.Mock(spotify={"client_id": "x", "client_secret": "y"})

    with pytest.raises(SystemExit) as exc:
        run_spotify_sync(ctx)
    assert exc.value.code == 1
    out = capsys.readouterr().out
    assert '"type": "summary"' in out
    assert '"status": "error"' in out


def test_run_spotify_sync_emits_summary_error_on_sysexit(mocker, capsys):
    """A SystemExit fail-fast (e.g. missing config section) must still emit the
    SUMMARY error contract."""
    import pytest as _pytest

    from spotify_to_tidal.cli.commands.spotify_sync import run_spotify_sync

    ctx = mocker.Mock()
    ctx.args = mocker.Mock(uri=None, sync_favorites=False)
    ctx.config = mocker.Mock(spotify=None)

    with _pytest.raises(SystemExit):
        run_spotify_sync(ctx)
    out = capsys.readouterr().out
    assert '"type": "summary"' in out
    assert '"status": "error"' in out
# --- --spotify-playlists mode (F1b) ------------------------------------------
def test_spotify_playlists_mode_syncs_each_id(mocker, capsys):
    """--spotify-playlists resolves each id and syncs the pairs, no favorites."""
    spotify_session, mocks = _patch_env(
        mocker,
        playlists_wrapper_stats={"total": 20, "matched": 18, "not_found": 2},
    )
    spotify_session.playlist.side_effect = [
        {"name": "PL A", "id": "id-a"},
        {"name": "PL B", "id": "id-b"},
    ]

    run_spotify_sync(
        _make_ctx(spotify_playlists=["id-a", "id-b"])
    )

    assert spotify_session.playlist.call_args_list == [
        mocker.call(playlist_id="id-a"),
        mocker.call(playlist_id="id-b"),
    ]
    mocks["favorites"].assert_not_called()
    summaries = _summary_lines(capsys)
    assert len(summaries) == 1
    assert summaries[0]["matched"] == 18
    assert summaries[0]["total"] == 20
    assert summaries[0]["not_found"] == 2
