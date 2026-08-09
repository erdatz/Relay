"""Filename helpers shared by all writers."""

from __future__ import annotations

import re
from datetime import datetime

__all__ = ["safe_filename", "timestamp"]


def safe_filename(name: str) -> str:
    """Return a filesystem-safe version of ``name``."""
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("_") or "playlist"


def timestamp() -> str:
    """Compact ``YYYYMMDD_HHMMSS`` timestamp."""
    return datetime.now().strftime("%Y%m%d_%H%M%S")
