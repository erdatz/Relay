"""Pretty-printing helpers shared by CLI commands."""

from __future__ import annotations

import json
from typing import Any

from ..domain.models import SyncResult
from ..infrastructure import ndjson

__all__ = [
    "format_analyze_stats",
    "format_sync_stats",
    "format_summary_line",
    "emit_summary",
]


def format_analyze_stats(stats: SyncResult) -> str:
    if not stats.get("total"):
        return "Playlist is empty."
    return (
        f"Analyzed {stats['total']} tracks in {stats['duration_seconds']}s: "
        f"{stats['matched']} matched, {stats['not_found']} not found "
        f"({stats['matched']/stats['total']*100:.1f}% success)"
    )


def format_sync_stats(target_name: str, stats: SyncResult) -> str:
    if not stats.get("total"):
        return f"Created empty Tidal playlist '{target_name}'."
    return (
        f"Synced to Tidal playlist '{target_name}': "
        f"{stats['matched']}/{stats['total']} tracks added "
        f"({stats['matched']/stats['total']*100:.1f}% success)"
    )


def summary_payload(
    *,
    status: str,
    matched: int,
    total: int,
    rate: float,
    cancelled: bool,
    not_found: int,
    skipped: int = 0,
    source_total: int = 0,
    failed: list | None = None,
) -> dict[str, Any]:
    """The SUMMARY payload shape (design D2): the fields the UI results
    screen consumes. Shared by the NDJSON event and the legacy line."""
    return {
        "status": status,
        "matched": matched,
        "total": total,
        "rate": round(float(rate), 1),
        "cancelled": bool(cancelled),
        "not_found": not_found,
        "skipped": skipped,
        "source_total": source_total,
        "failed": (failed or [])[:200],
        "failed_count": len(failed or []),
    }


def format_summary_line(
    *,
    status: str,
    matched: int,
    total: int,
    rate: float,
    cancelled: bool,
    not_found: int,
    skipped: int = 0,
    source_total: int = 0,
    failed: list | None = None,
) -> str:
    """Render the legacy ``SUMMARY <json>`` line the shell re-emits to the
    UI (design D2 / REQ-004) — the shell converts the NDJSON event back to
    this line so the renderer contract never changes.
    """
    payload = summary_payload(
        status=status,
        matched=matched,
        total=total,
        rate=rate,
        cancelled=cancelled,
        not_found=not_found,
        skipped=skipped,
        source_total=source_total,
        failed=failed,
    )
    return "SUMMARY " + json.dumps(payload, ensure_ascii=False)


def emit_summary(stats: SyncResult, elapsed: float, status: str = "ok") -> None:
    """Emit exactly one NDJSON ``summary`` event on stdout (REQ-004).

    Single implementation of the SUMMARY contract shared by every CLI
    command; the shell (``commands.rs``) parses the event and re-emits the
    legacy ``SUMMARY <json>`` line for the UI.
    """
    matched = stats.get("matched", 0)
    payload = summary_payload(
        status=status,
        matched=matched,
        total=stats.get("total", 0),
        rate=matched / elapsed if elapsed else 0.0,
        cancelled=bool(stats.get("cancelled", False)),
        not_found=stats.get("not_found", 0),
        skipped=stats.get("skipped", 0),
        source_total=stats.get("source_total", 0),
        failed=stats.get("failed"),
    )
    ndjson.emit({"type": "summary", **payload})
