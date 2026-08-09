"""Pretty-printing helpers shared by CLI commands."""

from __future__ import annotations

import json

__all__ = [
    "format_analyze_stats",
    "format_sync_stats",
    "format_summary_line",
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
    }
    return "SUMMARY " + json.dumps(payload, ensure_ascii=False)
