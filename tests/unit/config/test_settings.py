"""Tests for :mod:`spotify_to_tidal.config.settings` (derived tuning)."""

from spotify_to_tidal.config import AppConfig
from spotify_to_tidal.config.settings import YtmusicTuning


def test_inherits_top_level_tuning_capped_at_safe_default():
    tuning = YtmusicTuning.from_config(AppConfig({"max_concurrency": 10, "rate_limit": 10}))
    assert tuning.max_concurrency == 4
    assert tuning.rate_limit == 4.0


def test_conservative_top_level_tuning_is_inherited():
    tuning = YtmusicTuning.from_config(AppConfig({"max_concurrency": 2, "rate_limit": 3}))
    assert tuning.max_concurrency == 2
    assert tuning.rate_limit == 3.0


def test_ytmusic_block_overrides_each_key():
    tuning = YtmusicTuning.from_config(
        AppConfig(
            {
                "max_concurrency": 10,
                "rate_limit": 10,
                "ytmusic": {
                    "tidal_max_concurrency": 3,
                    "tidal_rate_limit": 5.5,
                },
            }
        )
    )
    assert tuning.max_concurrency == 3
    assert tuning.rate_limit == 5.5


def test_empty_config_yields_defaults():
    tuning = YtmusicTuning.from_config(AppConfig({}))
    assert tuning.max_concurrency == 4
    assert tuning.rate_limit == 4.0


def test_invalid_override_falls_back_to_inherited():
    tuning = YtmusicTuning.from_config(
        AppConfig(
            {
                "max_concurrency": 10,
                "rate_limit": 10,
                "ytmusic": {
                    "tidal_max_concurrency": "oops",
                    "tidal_rate_limit": -3,
                },
            }
        )
    )
    assert tuning.max_concurrency == 4
    assert tuning.rate_limit == 4.0
