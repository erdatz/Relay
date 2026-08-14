"""NDJSON line protocol between the engine (CLI) and the shell (Rust).

Every machine-consumable event the engine produces — ``PROGRESS``,
``SUMMARY`` and playlist listings — is emitted as **one JSON object per
line on stdout** (the shell parses it in ``commands.rs``). Human text
goes to stderr; the engine contract on stdout stays parseable.

Events:

* ``{"type": "progress", "matched", "total", "not_found"}``
* ``{"type": "summary", status, matched, total, rate, cancelled,
  not_found, skipped, source_total, failed, failed_count}``
* ``{"type": "playlist", "id", "count", "name", "liked"?}``
* ``{"type": "favorites", "count", "name"}`` (Tidal pseudo-playlist)
"""

from __future__ import annotations

import json
import sys
from typing import Any

__all__ = ["emit"]


def emit(event: dict[str, Any]) -> None:
    """Write one NDJSON event line to stdout (flushed).

    Flush is critical: the shell renders live progress from these lines,
    and stdout is block-buffered when piped.
    """
    print(json.dumps(event, ensure_ascii=False), file=sys.stdout, flush=True)
