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

from .schema import (
    MATCHING_MODES,
    MATCHING_ROUTES,
    MatchingMode,
    MatchingRoute,
    SyncSettings,
)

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

    # --- Sync tuning -------------------------------------------------------
    @property
    def max_concurrency(self) -> int:
        return int(self.data.get("max_concurrency", 10))

    @property
    def rate_limit(self) -> int:
        return int(self.data.get("rate_limit", 10))

    # --- Matcher rollout (Phase 5) ----------------------------------------
    def matching_mode(self, route: str) -> MatchingMode:
        """Per-route matcher mode: ``legacy`` (default), ``shadow`` or ``v2``.

        Unknown routes or unknown values degrade to ``legacy`` so a
        typo can never silently activate a different matcher.
        """
        if route not in MATCHING_ROUTES:
            return "legacy"
        raw = (self.data.get("matching") or {}).get("routes", {}).get(route)
        if raw in MATCHING_MODES:
            return raw  # type: ignore[return-value]
        return "legacy"

    def set_matching_mode(self, route: str, mode: str) -> None:
        """Set the per-route matcher mode (used by setup / tests)."""
        if route not in MATCHING_ROUTES or mode not in MATCHING_MODES:
            raise ValueError(f"unsupported matching route/mode: {route}/{mode}")
        matching = dict(self.data.get("matching") or {})
        routes = dict(matching.get("routes") or {})
        routes[route] = mode
        matching["routes"] = routes
        self.data["matching"] = matching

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
    """Load a YAML config file.

    Fails fast with a clear message when the file EXISTS but cannot be
    parsed as a YAML mapping (a broken config must never be silently
    ignored — ``ValueError`` carries the path and the reason).

    A missing file yields an empty config: the first-run / setup flows
    (``--ytmusic-oauth``, the browser-headers setup) legitimately start
    with no ``config.yml`` and create it. An empty or comments-only file
    parses as ``None`` and is likewise an empty config.
    """
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except FileNotFoundError:
        return AppConfig({})
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path} could not be read: {e}") from e
    except yaml.YAMLError as e:
        raise ValueError(f"{path} is not valid YAML: {e}") from e
    if data is None:
        # Archivo vacío o solo-comentarios: config vacía válida.
        return AppConfig({})
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a YAML mapping (found {type(data).__name__})")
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
