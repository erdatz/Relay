"""Pretty-printing helpers shared by CLI commands."""

from __future__ import annotations

import json
import sys

__all__ = [
    "format_analyze_stats",
    "format_sync_stats",
    "format_summary_line",
    "emit_summary",
]


def format_analyze_stats(stats: dict) -> str:
    if not stats.get("total"):
        return "Playlist is empty."
    return (
        f"Analyzed {stats['total']} tracks in {stats['duration_seconds']}s: "
        f"{stats['matched']} matched, {stats['not_found']} not found "
        f"({stats['matched']/stats['total']*100:.1f}% success)"
    )


def format_sync_stats(target_name: str, stats: dict) -> str:
    if not stats.get("total"):
        return f"Created empty Tidal playlist '{target_name}'."
    return (
        f"Synced to Tidal playlist '{target_name}': "
        f"{stats['matched']}/{stats['total']} tracks added "
        f"({stats['matched']/stats['total']*100:.1f}% success)"
    )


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
    """Render the single-line ``SUMMARY <json>`` contract (design D2).

    Emitted on stderr, exactly one line, last output. The ``SUMMARY``
    prefix survives the Electron merged stdout/stderr pump and is the
    parse contract for the UI (REQ-004).
    """
    payload = {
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
    return "SUMMARY " + json.dumps(payload, ensure_ascii=False)


def emit_summary(stats: dict, elapsed: float, status: str = "ok") -> None:
    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004).

    Single implementation of the SUMMARY contract shared by every CLI
    command (the legacy per-command ``_emit_summary`` variants duplicated
    the same payload shape with subtly different signatures).
    """
    matched = stats.get("matched", 0)
    print(
        format_summary_line(
            status=status,
            matched=matched,
            total=stats.get("total", 0),
            rate=matched / elapsed if elapsed else 0.0,
            cancelled=bool(stats.get("cancelled", False)),
            not_found=stats.get("not_found", 0),
            skipped=stats.get("skipped", 0),
            source_total=stats.get("source_total", 0),
            failed=stats.get("failed"),
        ),
        file=sys.stderr,
    )
