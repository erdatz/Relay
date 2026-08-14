"""Tests for the ``auth_desktop`` script (Tauri/Electron UI backend).

Covers the AUTH_OK contract the desktop shell relies on:

* ``AUTH_OK spotify`` / ``AUTH_OK tidal`` on the first stdout line,
* the Tidal session file per account (REQ-107/D8),
* clear failure messages on stderr with exit code 1,
* no prompts (the app spawns this script with piped stdio).
"""

from __future__ import annotations

import sys

import pytest

from spotify_to_tidal.scripts.auth_desktop import AUTH_OK_PREFIX, main

# ---------------------------------------------------------------------------
# Contrato de salida
# ---------------------------------------------------------------------------


def test_spotify_auth_prints_auth_ok_contract(mocker):
    open_mock = mocker.patch(
        "spotify_to_tidal.scripts.auth_desktop.open_spotify_session"
    )
    config_mock = mocker.Mock()
    config_mock.spotify = {"client_id": "cid", "client_secret": "csec"}
    mocker.patch("spotify_to_tidal.scripts.auth_desktop.load_config", return_value=config_mock)

    out = mocker.patch.object(sys, "stdout")
    main(["spotify"])

    open_mock.assert_called_once_with(
        {"client_id": "cid", "client_secret": "csec"}, cache_file=None
    )
    calls = "".join(str(c) for c in out.write.call_args_list)
    assert f"{AUTH_OK_PREFIX} spotify" in calls


def test_spotify_auth_uses_explicit_cache_file(mocker):
    open_mock = mocker.patch(
        "spotify_to_tidal.scripts.auth_desktop.open_spotify_session"
    )
    config_mock = mocker.Mock()
    config_mock.spotify = {"client_id": "cid", "client_secret": "csec"}
    mocker.patch("spotify_to_tidal.scripts.auth_desktop.load_config", return_value=config_mock)
    mocker.patch.object(sys, "stdout")

    main(["spotify", "--cache-file", ".cache-spotify-source"])

    open_mock.assert_called_once_with(
        {"client_id": "cid", "client_secret": "csec"},
        cache_file=".cache-spotify-source",
    )


def test_spotify_auth_fails_without_credentials(mocker):
    config_mock = mocker.Mock()
    config_mock.spotify = {}
    mocker.patch("spotify_to_tidal.scripts.auth_desktop.load_config", return_value=config_mock)
    open_mock = mocker.patch(
        "spotify_to_tidal.scripts.auth_desktop.open_spotify_session"
    )
    err = mocker.patch.object(sys, "stderr")

    with pytest.raises(SystemExit) as exc:
        main(["spotify"])

    assert exc.value.code == 1
    open_mock.assert_not_called()
    calls = "".join(str(c) for c in err.write.call_args_list)
    assert "client_id/client_secret" in calls


def test_tidal_auth_uses_account_session_file(mocker):
    open_mock = mocker.patch("spotify_to_tidal.scripts.auth_desktop.open_tidal_session")
    out = mocker.patch.object(sys, "stdout")

    main(["tidal", "--session-file", ".session_source.yml"])

    open_mock.assert_called_once_with(session_file=".session_source.yml")
    calls = "".join(str(c) for c in out.write.call_args_list)
    assert f"{AUTH_OK_PREFIX} tidal" in calls


def test_tidal_auth_defaults_session_file(mocker):
    open_mock = mocker.patch("spotify_to_tidal.scripts.auth_desktop.open_tidal_session")
    main(["tidal"])
    open_mock.assert_called_once_with(session_file=".session.yml")


def test_failure_reports_message_and_exits_1(mocker):
    mocker.patch(
        "spotify_to_tidal.scripts.auth_desktop.open_tidal_session",
        side_effect=RuntimeError("servidor caído"),
    )
    err = mocker.patch.object(sys, "stderr")

    with pytest.raises(SystemExit) as exc:
        main(["tidal"])

    assert exc.value.code == 1
    calls = "".join(str(c) for c in err.write.call_args_list)
    assert "servidor caído" in calls


def test_unknown_service_is_rejected():
    with pytest.raises(SystemExit) as exc:
        main(["unknown"])
    assert exc.value.code == 2  # argparse: choice inválido
