"""YAML config loader / saver.

The CLI goes through this module, so the file path and
the fallback semantics live in one place.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import os
import stat
import tempfile

import yaml

from .schema import SyncSettings

__all__ = ["DEFAULT_CONFIG_PATH", "AppConfig", "load_config", "save_config"]

DEFAULT_CONFIG_PATH = "config.yml"


class AppConfig:
    """Lightweight wrapper around the parsed config dict.

    Provides convenient typed-ish accessors without forcing every
    consumer to learn ``TypedDict`` indexing.
    """

    def __init__(self, data: SyncSettings | dict[str, Any] | None = None) -> None:
        self.data: dict[str, Any] = dict(data or {})

    # --- Spotify -----------------------------------------------------------
    @property
    def spotify(self) -> dict[str, Any]:
        return self.data.get("spotify", {}) or {}

    # --- YouTube Music -----------------------------------------------------
    @property
    def ytmusic(self) -> dict[str, Any]:
        return self.data.get("ytmusic", {}) or {}

    def ytmusic_headers_file(self, default: str = ".ytmusic_headers.json") -> str:
        raw = self.ytmusic.get("headers_file")
        # YAML puede dar bools/números; solo un string no-vacío es usable.
        return raw.strip() if isinstance(raw, str) and raw.strip() else default

    def ytmusic_user(self) -> str | None:
        return self.ytmusic.get("user")

    def ytmusic_client_id(self) -> str | None:
        return self.ytmusic.get("client_id")

    def ytmusic_client_secret(self) -> str | None:
        return self.ytmusic.get("client_secret")

    @property
    def ytmusic_tidal_max_concurrency(self) -> int:
        """Maximum in-flight Tidal calls for YouTube matching.

        Existing top-level tuning is inherited but capped at a safe default;
        the YouTube block can opt into a different explicit ceiling.
        """
        inherited = min(max(self.max_concurrency, 1), 4)
        raw = self.ytmusic.get("tidal_max_concurrency", inherited)
        try:
            value = int(raw)
        except (TypeError, ValueError):
            return inherited
        return value if value > 0 else inherited

    @property
    def ytmusic_tidal_rate_limit(self) -> float:
        """Initial/maximum Tidal request rate used by the adaptive governor."""
        inherited = min(max(float(self.rate_limit), 1.0), 4.0)
        raw = self.ytmusic.get("tidal_rate_limit", inherited)
        try:
            value = float(raw)
        except (TypeError, ValueError):
            return inherited
        return value if value > 0 else inherited

    # --- Sync tuning -------------------------------------------------------
    @property
    def max_concurrency(self) -> int:
        return int(self.data.get("max_concurrency", 10))

    @property
    def rate_limit(self) -> int:
        return int(self.data.get("rate_limit", 10))

    @property
    def sync_favorites_default(self) -> bool:
        return bool(self.data.get("sync_favorites_default", True))

    @property
    def excluded_playlists(self) -> set[str]:
        return {
            x.split(":")[-1] for x in (self.data.get("excluded_playlists") or [])
        }

    @property
    def sync_playlists(self) -> list[dict[str, str]]:
        return list(self.data.get("sync_playlists") or [])

    # --- Mutation helpers --------------------------------------------------
    def set_ytmusic(self, **kwargs: Any) -> None:
        cur = dict(self.ytmusic)
        cur.update({k: v for k, v in kwargs.items() if v is not None})
        self.data["ytmusic"] = cur

    def to_dict(self) -> dict[str, Any]:
        return dict(self.data)


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> AppConfig:
    """Load a YAML config file. Missing / invalid files yield an empty config."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
        if not isinstance(data, dict):
            data = {}
    except (OSError, yaml.YAMLError, UnicodeDecodeError):
        data = {}
    return AppConfig(data)


def save_config(config: AppConfig | dict[str, Any], path: str | Path = DEFAULT_CONFIG_PATH) -> None:
    """Write ``config`` to disk as YAML (atomically: temp file + rename)."""
    if isinstance(config, AppConfig):
        data = config.to_dict()
    else:
        data = dict(config)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # Modo objetivo: el del archivo existente (p.ej. 0600 con credenciales) o
    # 0600 si es nuevo (el write-back persiste client_id/client_secret). El
    # tmp se crea con mkstemp (0600, nombre único: no hay ventana 0644 con
    # secretos ni pisado entre procesos concurrentes) y se ajusta al modo
    # objetivo antes de escribir el contenido.
    old_mode = None
    try:
        old_mode = stat.S_IMODE(path.stat().st_mode)
    except OSError:
        old_mode = None
    target_mode = old_mode if old_mode is not None else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            os.chmod(tmp, target_mode)
            yaml.safe_dump(data, f, default_flow_style=False, allow_unicode=True)
        os.replace(tmp, path)
        if old_mode is not None:
            try:
                os.chmod(path, old_mode)
            except OSError:
                pass
    except BaseException:
        # Limpiar el tmp incluso ante KeyboardInterrupt/SystemExit, luego re-lanzar.
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
