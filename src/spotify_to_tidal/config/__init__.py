"""Configuration loading + typed schema.

Single source of truth for ``config.yml`` parsing — used by both the
CLI and the GUI.
"""

from .loader import (
    DEFAULT_CONFIG_PATH,
    AppConfig,
    load_config,
    save_config,
)
from .schema import (
    PlaylistMapping,
    SpotifySettings,
    SyncSettings,
    YtmusicSettings,
)
from .settings import YtmusicTuning

__all__ = [
    "DEFAULT_CONFIG_PATH",
    "AppConfig",
    "PlaylistMapping",
    "SpotifySettings",
    "SyncSettings",
    "YtmusicSettings",
    "YtmusicTuning",
    "load_config",
    "save_config",
]
