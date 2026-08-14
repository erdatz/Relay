"""Tests for the non-interactive ``ytmusic_browser_setup`` script.

Covers the contract the Electron UI relies on:

* success -> stdout ``AUTH_OK ytmusic`` + friendly line, exit 0
* failure -> clear stderr message + exit 1 for every failure mode (missing
  headers file, bad headers, unverified session, network errors, rejected
  session)
* config.yml write-back that preserves client_id/client_secret and never
  rewrites an existing config that cannot be parsed as a YAML mapping
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from spotify_to_tidal.scripts.ytmusic_browser_setup import (
    DEFAULT_HEADERS_FILE,
    main,
    run_setup,
    ytmusic_user_error,
)


def _invoke(argv: list[str]) -> int:
    """Run the script's main() directly and return the exit code."""
    with pytest.raises(SystemExit) as excinfo:
        main(argv)
    return excinfo.value.code


def _user_error(msg: str):
    """Build a YTMusicUserError instance for the installed ytmusicapi."""
    return ytmusic_user_error()(msg)


def _headers_in(
    tmp_path: Path, name: str = "headers.txt", content: str | None = None
) -> Path:
    path = tmp_path / name
    path.write_text(
        content
        if content is not None
        else (
            "Host: music.youtube.com\n"
            "Cookie: SAPISID=a; SID=b\n"
            "X-Goog-AuthUser: 0\n"
            "X-Goog-Visitor-Id: v\n"
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def ytmusic_mocks(mocker):
    """Patch ytmusicapi.setup / ytmusicapi.YTMusic.

    The script imports ytmusicapi lazily inside run_setup(), so the real
    module attributes are its dependency surface; patching them here is
    equivalent to patching inside the script's module namespace.
    """

    def _fake_setup(filepath=None, headers_raw=None):
        Path(filepath).write_text('{"fake": "headers"}', encoding="utf-8")

    setup = mocker.patch("ytmusicapi.setup", side_effect=_fake_setup)
    client = mocker.Mock()
    client.get_library_playlists.return_value = []
    # A valid session: the browse probe reports logged_in=1.
    client._send_request.return_value = {
        "responseContext": {
            "serviceTrackingParams": [{"params": [{"key": "logged_in", "value": "1"}]}]
        }
    }
    ytmusic = mocker.patch("ytmusicapi.YTMusic", return_value=client)
    return SimpleNamespace(setup=setup, client=client, ytmusic=ytmusic)


# ---------------------------------------------------------------------------
# Success
# ---------------------------------------------------------------------------

def test_success_prints_auth_ok_and_exits_zero(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)
    out = tmp_path / DEFAULT_HEADERS_FILE
    cfg = tmp_path / "config.yml"

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(out),
            "--config", str(cfg),
        ]
    )

    assert code == 0
    captured = capsys.readouterr()
    assert "AUTH_OK ytmusic" in captured.out  # contrato de la UI: primera línea
    assert "saved" in captured.err  # texto humano a stderr
    # setup wrote the file (fake) and YTMusic verified the session.
    assert out.read_text(encoding="utf-8") == '{"fake": "headers"}'
    ytmusic_mocks.setup.assert_called_once()
    assert ytmusic_mocks.setup.call_args.kwargs["filepath"] == str(out)
    assert "Cookie:" in ytmusic_mocks.setup.call_args.kwargs["headers_raw"]
    ytmusic_mocks.ytmusic.assert_called_once_with(str(out))
    # The session probe ran (logged_in marker) plus the legacy list check.
    ytmusic_mocks.client._send_request.assert_called_once()
    ytmusic_mocks.client.get_library_playlists.assert_called_once_with(limit=1)
    # No config file and default headers name -> nothing written back.
    assert not cfg.exists()


def test_json_blob_input_warns_but_passes_through(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(
        tmp_path, content='{"cookie": "x", "x-goog-authuser": "0"}'
    )

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 0
    assert "JSON blob" in capsys.readouterr().err
    # Passed through unchanged to ytmusicapi.setup.
    raw = ytmusic_mocks.setup.call_args.kwargs["headers_raw"]
    assert raw.lstrip().startswith("{")

# ---------------------------------------------------------------------------
# Failure modes
# ---------------------------------------------------------------------------

def test_setup_rejects_headers_missing_cookie(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path, content="Cookie: a\n")
    ytmusic_mocks.setup.side_effect = _user_error(
        "The following entries are missing in your headers: x-goog-authuser."
        " Please try a different request (such as /browse) and make sure you"
        " are logged in."
    )

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "missing" in err
    assert "logged in" in err
    assert "AUTH_OK" not in capsys.readouterr().out


def test_verify_user_error_advises_relogin(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)
    ytmusic_mocks.client.get_library_playlists.side_effect = _user_error(
        "Please provide valid authentication"
    )

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "logged in" in err
    assert "Re-copy" in err


def test_verify_network_error_mentions_connection(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)
    out = tmp_path / DEFAULT_HEADERS_FILE
    ytmusic_mocks.client.get_library_playlists.side_effect = RuntimeError(
        "connection refused"
    )

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(out),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "connection" in err.lower()
    # The headers file itself was already saved before the verification step.
    assert out.exists()


def test_verify_rejected_session_error_dict(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)
    ytmusic_mocks.client.get_library_playlists.return_value = {
        "error": "LOGIN_REQUIRED"
    }

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    assert "LOGIN_REQUIRED" in capsys.readouterr().err


def test_verify_logged_out_session_fails(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    """A session whose probe reports logged_in=0 must be rejected.

    YouTube Music answers HTTP 200 with logged_in=0 for logged-out cookies,
    so get_library_playlists returning [] alone used to pass the check.
    """
    src = _headers_in(tmp_path)
    ytmusic_mocks.client._send_request.return_value = {
        "responseContext": {
            "serviceTrackingParams": [{"params": [{"key": "logged_in", "value": "0"}]}]
        }
    }

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "logged in" in err
    assert "AUTH_OK" not in err


def test_verify_without_logged_in_marker_falls_back_to_legacy_check(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    """If the API stops reporting the marker, the legacy checks still run."""
    src = _headers_in(tmp_path)
    ytmusic_mocks.client._send_request.return_value = {"responseContext": {}}
    ytmusic_mocks.client.get_library_playlists.return_value = {"error": "LOGIN_REQUIRED"}

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    assert "LOGIN_REQUIRED" in capsys.readouterr().err


def test_setup_generic_error_fails_clearly(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)
    ytmusic_mocks.setup.side_effect = RuntimeError("boom")

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    assert "boom" in capsys.readouterr().err


def test_missing_headers_in_file_fails_clearly(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    code = _invoke(
        [
            "--headers-in", str(tmp_path / "nope.txt"),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    assert "not found" in capsys.readouterr().err
    ytmusic_mocks.setup.assert_not_called()


def test_refuses_to_overwrite_oauth_token_file(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    src = _headers_in(tmp_path)

    code = _invoke(
        [
            "--headers-in", str(src),
            "--headers-out", str(tmp_path / "oauth.json"),
            "--config", str(tmp_path / "config.yml"),
        ]
    )

    assert code == 1
    assert "OAuth" in capsys.readouterr().err
    ytmusic_mocks.setup.assert_not_called()
    assert not (tmp_path / "oauth.json").exists()


# ---------------------------------------------------------------------------
# Config write-back
# ---------------------------------------------------------------------------

def test_write_back_updates_headers_file_and_preserves_credentials(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"
    cfg.write_text(
        "ytmusic:\n"
        "  headers_file: oauth.json\n"
        "  client_id: X\n"
        "  client_secret: Y\n",
        encoding="utf-8",
    )
    out = tmp_path / DEFAULT_HEADERS_FILE

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(out),
            "--config", str(cfg),
        ]
    )

    assert code == 0
    data = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    assert data["ytmusic"]["headers_file"] == DEFAULT_HEADERS_FILE
    # set_ytmusic only applies non-None kwargs: credentials preserved.
    assert data["ytmusic"]["client_id"] == "X"
    assert data["ytmusic"]["client_secret"] == "Y"


def test_no_config_file_is_not_created(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(cfg),
        ]
    )

    assert code == 0
    assert not cfg.exists()


def test_config_without_headers_file_is_not_modified(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"
    original = "spotify:\n  client_id: s\nmax_concurrency: 5\n"
    cfg.write_text(original, encoding="utf-8")

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(cfg),
        ]
    )

    assert code == 0
    assert cfg.read_text(encoding="utf-8") == original


def test_config_already_pointing_at_headers_file_untouched(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"
    original = (
        "# keep this comment\n"
        "ytmusic:\n"
        "  headers_file: " + DEFAULT_HEADERS_FILE + "\n"
    )
    cfg.write_text(original, encoding="utf-8")

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(tmp_path / DEFAULT_HEADERS_FILE),
            "--config", str(cfg),
        ]
    )

    assert code == 0
    # No rewrite: the pointer already matched, so even comments survive.
    assert cfg.read_text(encoding="utf-8") == original


def test_invalid_yaml_config_is_not_rewritten(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"
    original = "ytmusic:\n  headers_file: [unclosed\n"
    cfg.write_text(original, encoding="utf-8")
    out = tmp_path / "custom.json"  # basename differs -> write-back needed

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(out),
            "--config", str(cfg),
        ]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "not valid YAML" in err
    assert "saved" in err  # message says the headers file was already saved
    assert cfg.read_text(encoding="utf-8") == original
    assert out.exists()


def test_non_mapping_config_is_not_rewritten(
    ytmusic_mocks, tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "config.yml"
    original = "- a\n- b\n"
    cfg.write_text(original, encoding="utf-8")

    code = _invoke(
        [
            "--headers-in", str(_headers_in(tmp_path)),
            "--headers-out", str(tmp_path / "custom.json"),
            "--config", str(cfg),
        ]
    )

    assert code == 1
    assert "not a YAML mapping" in capsys.readouterr().err
    assert cfg.read_text(encoding="utf-8") == original
