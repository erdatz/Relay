"""CSV export of YT Music → Tidal match results."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterable

from ._filename import safe_filename, timestamp
from ..models import TrackRecord

__all__ = ["write_match_csv", "FIELDNAMES"]


FIELDNAMES = [
    "status",
    "yt_id",
    "title",
    "artists",
    "album",
    "duration_seconds",
    "ytmusic_url",
    "tidal_id",
    "tidal_title",
    "tidal_artist",
    "tidal_url",
    "match_score",
    "reason",
]


def _row_from_matched(m: TrackRecord) -> dict:
    return {
        "status": "matched",
        "yt_id": m.get("yt_id", "") or m.get("source_id", ""),
        "title": m.get("yt_title", "") or m.get("source_title", ""),
        "artists": ", ".join(
            m.get("yt_artists", []) or m.get("source_artists", []) or []
        ),
        "album": "",
        "duration_seconds": (
            (m.get("yt_duration") or m.get("source_duration_ms") or 0) // 1000
        ),
        "ytmusic_url": m.get("yt_url", "") or m.get("source_url", ""),
        "tidal_id": m.get("tidal_id", "") or m.get("target_id", ""),
        "tidal_title": m.get("tidal_title", "") or m.get("target_title", ""),
        "tidal_artist": m.get("tidal_artist", "") or m.get("target_artist", ""),
        "tidal_url": m.get("tidal_url", "") or m.get("target_url", ""),
        "match_score": m.get("score", ""),
        "reason": "",
    }


def _row_from_not_found(n: TrackRecord) -> dict:
    return {
        "status": "not_found",
        "yt_id": n.get("yt_id", "") or n.get("source_id", ""),
        "title": n.get("yt_title", "") or n.get("source_title", ""),
        "artists": ", ".join(
            n.get("yt_artists", []) or n.get("source_artists", []) or []
        ),
        "album": "",
        "duration_seconds": (
            (n.get("yt_duration") or n.get("source_duration_ms") or 0) // 1000
        ),
        "ytmusic_url": n.get("yt_url", "") or n.get("source_url", ""),
        "tidal_id": "",
        "tidal_title": "",
        "tidal_artist": "",
        "tidal_url": "",
        "match_score": "",
        "reason": n.get("reason", ""),
    }


def write_match_csv(
    matched: Iterable[TrackRecord],
    not_found: Iterable[TrackRecord],
    playlist_name: str,
    output_dir: str,
) -> str:
    """Write a single CSV row per track and return the file path."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"ytmusic_match_{safe_filename(playlist_name)}_{timestamp()}.csv"
    path = out_dir / fname

    rows = [_row_from_matched(m) for m in matched]
    rows += [_row_from_not_found(n) for n in not_found]

    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)
    return str(path)
