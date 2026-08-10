"""Credential/session file location policy.

The Electron app (Relay) launches every CLI invocation with the
``RELAY_SESSION_DIR`` environment variable pointing at a per-app-launch
directory. Short-lived authorization artifacts (Spotify token cache, Tidal
session files) are written there, and the app wipes that directory when it
quits — so the product promise "authorization expires when the app closes"
is actually honoured.

Standalone CLI usage (no env var) keeps the legacy behaviour: session files
land in the working directory as before. In both modes, session files are
chmod 0600 on POSIX.
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_SESSION_DIR = "RELAY_SESSION_DIR"


def session_dir() -> Path | None:
    """Return the app-scoped session directory, or None when unset."""
    raw = os.environ.get(ENV_SESSION_DIR)
    if not raw:
        return None
    path = Path(raw)
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return path


def resolve_session_path(relpath: str) -> str:
    """Rebase a relative session file path into the session directory.

    Absolute paths pass through unchanged, as do all paths when the env
    var is unset (standalone CLI usage).
    """
    if os.path.isabs(relpath) or relpath.startswith("/"):
        return relpath
    base = session_dir()
    if base is None:
        return relpath
    target = base / relpath
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return str(target)


def chmod_private(path: str) -> None:
    """Best-effort 0600 on POSIX; no-op where chmod is unavailable."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
