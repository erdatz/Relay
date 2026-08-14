"""Tests for the YouTube Music OAuth setup command (``run_oauth``).

Covers the G2/G3 CLI contract:
- non-TTY + missing creds -> fail fast (SystemExit) before any prompt (CLI-2);
- TTY + missing creds -> interactive input/getpass flow preserved (CLI-3);
- successful OAuth -> oauth.json + ytmusic config write-back (CLI-4/CFG-1);
- setup_oauth failure -> SystemExit with no config write (CLI-4 scenario 2).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from spotify_to_tidal.cli.commands.ytmusic_setup import run_oauth
from spotify_to_tidal.config import AppConfig, load_config, save_config


def _make_ctx(config_path, client_id=None, client_secret=None):
    """Mirror cli/app.py ``_build_context``: ctx.config is the config loaded
    from ``args.config`` when the file exists (else an empty AppConfig).

    A broken file now fails fast in ``load_config`` (the app exits before
    dispatch); these tests exercise ``run_oauth``'s own re-read guard, so
    the ctx is built with an empty snapshot as if dispatch had succeeded.
    """
    try:
        config = (
            load_config(config_path)
            if config_path and os.path.exists(config_path)
            else AppConfig()
        )
    except ValueError:
        config = AppConfig()
    return SimpleNamespace(
        args=SimpleNamespace(config=config_path),
        config=config,
        ytmusic_headers=".ytmusic_headers.json",
        ytmusic_client_id=client_id,
        ytmusic_client_secret=client_secret,
    )


def test_run_oauth_non_tty_missing_creds_fails_fast(mocker, monkeypatch):
    """CLI-2: stdin not a TTY + no creds -> SystemExit naming the missing
    keys/config file, before input()/getpass()/setup_oauth are reached."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    ctx = _make_ctx(None)
    input_mock = mocker.patch("builtins.input")
    getpass_mock = mocker.patch("getpass.getpass")
    setup_mock = mocker.patch("ytmusicapi.setup_oauth")

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    message = str(exc_info.value.code)
    assert "client_id" in message
    assert "client_secret" in message
    assert "config.yml" in message
    input_mock.assert_not_called()
    getpass_mock.assert_not_called()
    setup_mock.assert_not_called()


def test_run_oauth_tty_missing_creds_prompts(mocker, monkeypatch, tmp_path):
    """CLI-3: stdin IS a TTY + no creds -> input()/getpass() prompts keep
    working and the flow proceeds with the entered values."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    ctx = _make_ctx(str(tmp_path / "config.yml"))
    input_mock = mocker.patch("builtins.input", return_value="cid")
    getpass_mock = mocker.patch("getpass.getpass", return_value="csec")
    setup_mock = mocker.patch("ytmusicapi.setup_oauth")

    run_oauth(ctx)

    input_mock.assert_called_once_with("Enter Client ID: ")
    getpass_mock.assert_called_once_with("Enter Client Secret: ")
    setup_mock.assert_called_once_with(
        client_id="cid",
        client_secret="csec",
        filepath="oauth.json",
        open_browser=True,
    )


def test_run_oauth_non_tty_placeholder_creds_fails_fast(mocker, monkeypatch):
    """G2b: template placeholders count as missing creds for the non-TTY
    fail-fast (mirrors the main.js G2a check)."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    ctx = _make_ctx(None, client_id="your_client_id", client_secret="your_client_secret")
    setup_mock = mocker.patch("ytmusicapi.setup_oauth")

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    assert "client_id" in str(exc_info.value.code)
    setup_mock.assert_not_called()


def test_run_oauth_success_writes_oauth_and_config(mocker, monkeypatch, tmp_path):
    """CLI-4/CFG-1: successful OAuth writes oauth.json AND persists the
    ytmusic block (headers_file/client_id/client_secret), preserving
    unrelated top-level keys (spotify, max_concurrency)."""
    cfg_path = tmp_path / "config.yml"
    save_config(
        AppConfig({"spotify": {"client_id": "sp"}, "max_concurrency": 7}),
        cfg_path,
    )
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        # Emula el setup real: escribe el token file que chmod_private protege.
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")

    setup_mock = mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    monkeypatch.chdir(tmp_path)

    run_oauth(ctx)

    setup_mock.assert_called_once_with(
        client_id="cid",
        client_secret="csec",
        filepath="oauth.json",
        open_browser=True,
    )
    assert (tmp_path / "oauth.json").exists()

    loaded = load_config(cfg_path)
    assert loaded.ytmusic_headers_file() == "oauth.json"
    assert loaded.ytmusic_client_id() == "cid"
    assert loaded.ytmusic_client_secret() == "csec"
    assert loaded.spotify == {"client_id": "sp"}
    assert loaded.max_concurrency == 7


def test_run_oauth_setup_failure_exits(mocker, monkeypatch, tmp_path):
    """setup_oauth failure -> SystemExit with 'OAuth setup failed' and no
    config write-back (config file stays byte-identical)."""
    cfg_path = tmp_path / "config.yml"
    original = "spotify:\n  client_id: sp\n"
    cfg_path.write_text(original, encoding="utf-8")
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")
    mocker.patch("ytmusicapi.setup_oauth", side_effect=Exception("boom"))
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    assert "OAuth setup failed" in str(exc_info.value.code)
    assert cfg_path.read_text(encoding="utf-8") == original


def test_run_oauth_invalid_yaml_config_not_rewritten(mocker, monkeypatch, tmp_path):
    """G3 fix: a config.yml that exists but is not parseable YAML must NOT be
    rewritten by the write-back (would destroy spotify/max_concurrency keys);
    exit with a clear message, oauth.json kept."""
    cfg_path = tmp_path / "config.yml"
    original = "spotify:\n  client_id: sp\n  client_secret: [unclosed\n"
    cfg_path.write_text(original, encoding="utf-8")
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")

    mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    assert "not valid YAML" in str(exc_info.value.code)
    assert cfg_path.read_text(encoding="utf-8") == original
    assert (tmp_path / "oauth.json").exists()


def test_run_oauth_writeback_failure_distinct_message(mocker, monkeypatch, tmp_path):
    """G3 fix: OAuth success + config write-back failure must NOT be reported
    as 'OAuth setup failed'; the message distinguishes the failure stage."""
    cfg_path = tmp_path / "config.yml"
    cfg_path.write_text("spotify:\n  client_id: sp\n", encoding="utf-8")
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")

    mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    from spotify_to_tidal.cli import commands

    mocker.patch.object(commands.ytmusic_setup, "save_config", side_effect=OSError("locked"))
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    code = str(exc_info.value.code)
    assert code != 0
    assert "OAuth succeeded" in code
    assert "config.yml could not be updated" in code
    assert "OAuth setup failed" not in code


def test_run_browser_setup_refuses_oauth_file(mocker):
    """G3 fix: --ytmusic-setup must refuse to overwrite an OAuth token file
    with browser headers (after the write-back, config points to oauth.json)."""
    from spotify_to_tidal.cli.commands.ytmusic_setup import run_browser_setup

    ctx = SimpleNamespace(ytmusic_headers="oauth.json")
    setup_mock = mocker.patch("ytmusicapi.setup")

    with pytest.raises(SystemExit) as exc_info:
        run_browser_setup(ctx)

    assert exc_info.value.code != 0
    assert "Refusing to overwrite" in str(exc_info.value.code)
    setup_mock.assert_not_called()


def test_run_oauth_writes_fresh_config_not_stale_snapshot(mocker, monkeypatch, tmp_path):
    """G3 fix: the write-back must persist the CURRENT file contents, not the
    process-start snapshot. Edits made to config.yml during the browser flow
    (here: a key added by the setup side effect) must survive the write-back."""
    cfg_path = tmp_path / "config.yml"
    save_config(
        AppConfig({"spotify": {"client_id": "sp"}}),
        cfg_path,
    )
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        # Emula el setup real + una edicion concurrente del usuario:
        # oauth.json se escribe y config.yml gana max_concurrency en disco.
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")
        cfg_path.write_text(
            "spotify:\n  client_id: sp\nmax_concurrency: 9\n",
            encoding="utf-8",
        )

    mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    monkeypatch.chdir(tmp_path)

    run_oauth(ctx)

    loaded = load_config(cfg_path)
    assert loaded.ytmusic_headers_file() == "oauth.json"
    assert loaded.max_concurrency == 9  # la edicion concurrente sobrevive
    assert loaded.spotify == {"client_id": "sp"}


def test_run_oauth_non_dict_yaml_not_rewritten(mocker, monkeypatch, tmp_path):
    """G3 fix: a config.yml that parses as valid YAML but is not a mapping
    (e.g. a list) must NOT be rewritten either; exit with a clear message."""
    cfg_path = tmp_path / "config.yml"
    original = "- item\n- other\n"
    cfg_path.write_text(original, encoding="utf-8")
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")

    mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    assert "not a YAML mapping" in str(exc_info.value.code)
    assert cfg_path.read_text(encoding="utf-8") == original


def test_run_oauth_empty_config_yaml_written(mocker, monkeypatch, tmp_path):
    """G3 fix: an empty or comment-only config.yml is a valid empty config
    (mirroring load_config); the write-back persists the ytmusic block without
    the 'not a YAML mapping' exit."""
    cfg_path = tmp_path / "config.yml"
    cfg_path.write_text("# comentario\n", encoding="utf-8")
    ctx = _make_ctx(str(cfg_path), client_id="cid", client_secret="csec")

    def _fake_setup_oauth(**kwargs):
        Path(kwargs["filepath"]).write_text("{}", encoding="utf-8")

    mocker.patch("ytmusicapi.setup_oauth", side_effect=_fake_setup_oauth)
    monkeypatch.chdir(tmp_path)

    run_oauth(ctx)

    loaded = load_config(cfg_path)
    assert loaded.ytmusic_headers_file() == "oauth.json"
    assert loaded.ytmusic_client_id() == "cid"
    assert loaded.ytmusic_client_secret() == "csec"


def test_run_oauth_boolean_creds_fail_fast(mocker, monkeypatch):
    """G2 fix: non-string YAML scalars (client_id: true) must not crash with
    AttributeError; the fail-fast path reports missing creds instead."""
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    ctx = _make_ctx(None, client_id=True, client_secret="csec")
    setup_mock = mocker.patch("ytmusicapi.setup_oauth")

    with pytest.raises(SystemExit) as exc_info:
        run_oauth(ctx)

    assert exc_info.value.code != 0
    assert "client_id" in str(exc_info.value.code)
    setup_mock.assert_not_called()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes only")
def test_save_config_preserves_file_mode(tmp_path):
    """G3 fix: atomic save must not widen a private config (0600) to the
    temp file's default mode (0644)."""
    cfg_path = tmp_path / "config.yml"
    cfg_path.write_text("a: 1\n", encoding="utf-8")
    cfg_path.chmod(0o600)

    save_config(AppConfig({"a": 1, "ytmusic": {"headers_file": "oauth.json"}}), cfg_path)

    import stat as stat_module

    assert stat_module.S_IMODE(cfg_path.stat().st_mode) == 0o600
