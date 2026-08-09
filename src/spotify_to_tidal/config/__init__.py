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

__all__ = [
    "DEFAULT_CONFIG_PATH",
    "AppConfig",
    "PlaylistMapping",
    "SpotifySettings",
    "SyncSettings",
    "YtmusicSettings",
    "load_config",
    "save_config",
]
