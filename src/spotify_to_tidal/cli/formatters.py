"""Pretty-printing helpers shared by CLI commands."""

from __future__ import annotations

__all__ = [
    "format_analyze_stats",
    "format_sync_stats",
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
