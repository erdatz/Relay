"""Tests for :mod:`spotify_to_tidal.config.loader`."""

from pathlib import Path

import yaml

from spotify_to_tidal.config import AppConfig, load_config, save_config


def test_load_config_missing_file_returns_empty(tmp_path: Path):
    cfg = load_config(tmp_path / "does_not_exist.yml")
    assert cfg.data == {}
    assert cfg.spotify == {}


def test_load_config_invalid_yaml_returns_empty(tmp_path: Path):
    bad = tmp_path / "bad.yml"
    bad.write_text("::: not yaml :::", encoding="utf-8")
    cfg = load_config(bad)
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


def test_ytmusic_tidal_limits_have_safe_defaults_and_specific_overrides():
    inherited = AppConfig({"max_concurrency": 10, "rate_limit": 10})
    assert inherited.ytmusic_tidal_max_concurrency == 4
    assert inherited.ytmusic_tidal_rate_limit == 4.0

    conservative = AppConfig({"max_concurrency": 2, "rate_limit": 3})
    assert conservative.ytmusic_tidal_max_concurrency == 2
    assert conservative.ytmusic_tidal_rate_limit == 3.0

    specific = AppConfig(
        {
            "max_concurrency": 10,
            "rate_limit": 10,
            "ytmusic": {
                "tidal_max_concurrency": 3,
                "tidal_rate_limit": 5.5,
            },
        }
    )
    assert specific.ytmusic_tidal_max_concurrency == 3
    assert specific.ytmusic_tidal_rate_limit == 5.5
