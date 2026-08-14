"""Tests for :mod:`spotify_to_tidal.config.loader`."""

from pathlib import Path

import pytest
import yaml

from spotify_to_tidal.config import AppConfig, load_config, save_config


def test_load_config_missing_file_returns_empty(tmp_path: Path):
    """First-run / setup flows legitimately start with no config.yml."""
    cfg = load_config(tmp_path / "does_not_exist.yml")
    assert cfg.data == {}
    assert cfg.spotify == {}


def test_load_config_invalid_yaml_fails_fast(tmp_path: Path):
    """A broken config file must never be silently ignored: load_config
    raises a clear ValueError instead of yielding an empty config."""
    bad = tmp_path / "bad.yml"
    bad.write_text("::: not yaml :::", encoding="utf-8")
    with pytest.raises(ValueError, match="not valid YAML"):
        load_config(bad)


def test_load_config_non_mapping_fails_fast(tmp_path: Path):
    """A YAML file that parses but is not a mapping (e.g. a list) is also
    a broken config: clear ValueError, no silent empty config."""
    bad = tmp_path / "list.yml"
    bad.write_text("- a\n- b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not a YAML mapping"):
        load_config(bad)


def test_load_config_empty_file_is_empty_config(tmp_path: Path):
    """An empty / comments-only file is a valid empty config (the setup
    flows write into it afterwards)."""
    empty = tmp_path / "empty.yml"
    empty.write_text("# nothing yet\n", encoding="utf-8")
    cfg = load_config(empty)
    assert cfg.data == {}


def test_load_config_parses_full_yaml(tmp_path: Path):
    p = tmp_path / "config.yml"
    p.write_text(
        yaml.safe_dump(
            {
                "spotify": {"client_id": "abc", "username": "me"},
                "sync_favorites_default": False,
                "max_concurrency": 7,
                "rate_limit": 5,
                "excluded_playlists": ["spotify:playlist:abc"],
                "ytmusic": {
                    "headers_file": "oauth.json",
                    "client_id": "cid",
                    "client_secret": "csec",
                },
            }
        ),
        encoding="utf-8",
    )
    cfg = load_config(p)
    assert cfg.spotify["client_id"] == "abc"
    assert cfg.sync_favorites_default is False
    assert cfg.max_concurrency == 7
    assert cfg.rate_limit == 5
    assert "abc" in cfg.excluded_playlists
    assert cfg.ytmusic_headers_file() == "oauth.json"
    assert cfg.ytmusic_client_id() == "cid"
    assert cfg.ytmusic_client_secret() == "csec"


def test_save_config_roundtrips(tmp_path: Path):
    p = tmp_path / "out.yml"
    cfg = AppConfig({"spotify": {"username": "x"}, "sync_favorites_default": True})
    save_config(cfg, p)
    loaded = load_config(p)
    assert loaded.spotify == {"username": "x"}
    assert loaded.sync_favorites_default is True


def test_appconfig_set_ytmusic_merges():
    cfg = AppConfig({"ytmusic": {"client_id": "old"}})
    cfg.set_ytmusic(headers_file="new.json", client_id="new")
    assert cfg.ytmusic_headers_file() == "new.json"
    assert cfg.ytmusic_client_id() == "new"


def test_ytmusic_accessors_default_when_block_absent():
    """CFG-1/CFG-2: absent ytmusic block -> default headers file, None creds."""
    for cfg in (AppConfig(), AppConfig({"spotify": {}})):
        assert cfg.ytmusic_headers_file() == ".ytmusic_headers.json"
        assert cfg.ytmusic_client_id() is None
        assert cfg.ytmusic_client_secret() is None


def test_set_ytmusic_merge_and_save_roundtrip(tmp_path):
    """CFG-1: set_ytmusic + save_config + load_config preserves the three
    written keys AND unrelated pre-existing keys (accepted comment loss)."""
    p = tmp_path / "config.yml"
    cfg = AppConfig({"spotify": {"client_id": "sp"}, "max_concurrency": 7})
    cfg.set_ytmusic(
        headers_file="oauth.json",
        client_id="cid",
        client_secret="csec",
    )
    save_config(cfg, p)
    loaded = load_config(p)
    assert loaded.ytmusic_headers_file() == "oauth.json"
    assert loaded.ytmusic_client_id() == "cid"
    assert loaded.ytmusic_client_secret() == "csec"
    assert loaded.spotify == {"client_id": "sp"}
    assert loaded.max_concurrency == 7
