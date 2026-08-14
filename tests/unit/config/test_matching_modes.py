"""Tests for the per-route matcher mode feature flag (Phase 5)."""

import yaml

from spotify_to_tidal.config import AppConfig, load_config, save_config


ROUTES = (
    "tidal_to_spotify",
    "ytmusic_to_spotify",
    "tidal_to_ytmusic",
    "spotify_to_ytmusic",
    "spotify_to_tidal",
    "ytmusic_to_tidal",
)


def test_matching_mode_defaults_to_legacy():
    assert AppConfig().matching_mode("tidal_to_spotify") == "legacy"
    assert AppConfig({"spotify": {}}).matching_mode("ytmusic_to_tidal") == "legacy"


def test_matching_mode_reads_configured_route_mode():
    cfg = AppConfig({"matching": {"routes": {"tidal_to_spotify": "v2"}}})
    assert cfg.matching_mode("tidal_to_spotify") == "v2"
    assert cfg.matching_mode("ytmusic_to_spotify") == "legacy"


def test_matching_mode_accepts_shadow():
    cfg = AppConfig({"matching": {"routes": {"spotify_to_tidal": "shadow"}}})
    assert cfg.matching_mode("spotify_to_tidal") == "shadow"


def test_matching_mode_rejects_unknown_values_with_legacy_fallback():
    cfg = AppConfig({"matching": {"routes": {"tidal_to_spotify": "fast"}}})
    assert cfg.matching_mode("tidal_to_spotify") == "legacy"
    assert cfg.matching_mode("unknown_route") == "legacy"


def test_matching_modes_persist_roundtrip(tmp_path):
    p = tmp_path / "config.yml"
    cfg = AppConfig(
        {"matching": {"routes": {"tidal_to_spotify": "v2", "ytmusic_to_tidal": "shadow"}}}
    )
    save_config(cfg, p)
    loaded = load_config(p)
    assert loaded.matching_mode("tidal_to_spotify") == "v2"
    assert loaded.matching_mode("ytmusic_to_tidal") == "shadow"


def test_config_yaml_parses_matching_section(tmp_path):
    p = tmp_path / "config.yml"
    p.write_text(
        yaml.safe_dump({"matching": {"routes": {"tidal_to_spotify": "v2"}}}),
        encoding="utf-8",
    )
    cfg = load_config(p)
    assert cfg.matching_mode("tidal_to_spotify") == "v2"
    assert cfg.matching_mode("spotify_to_tidal") == "legacy"


def test_all_routes_default_to_legacy_when_section_absent():
    cfg = AppConfig()
    for route in ROUTES:
        assert cfg.matching_mode(route) == "legacy"
