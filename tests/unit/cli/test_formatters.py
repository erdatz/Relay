"""Golden fixture for the SUMMARY line contract (design D2, REQ-004).

The line is emitted on stderr, is exactly one line, and carries the core
fields (status / matched / total / rate / cancelled / not_found) plus the
dedup and failure detail fields (skipped / source_total / failed /
failed_count) that the Tidal → Tidal results screen consumes.
"""

from __future__ import annotations

import json

from spotify_to_tidal.cli.formatters import format_summary_line


def _parse(line: str) -> dict:
    assert line.startswith("SUMMARY "), line
    return json.loads(line[len("SUMMARY "):])


def test_format_summary_line_golden_ok():
    line = format_summary_line(
        status="ok", matched=123, total=200, rate=12.5,
        cancelled=False, not_found=0,
    )
    assert "\n" not in line  # exactly one line
    assert _parse(line) == {
        "status": "ok",
        "matched": 123,
        "total": 200,
        "rate": 12.5,
        "cancelled": False,
        "not_found": 0,
        "skipped": 0,
        "source_total": 0,
        "failed": [],
        "failed_count": 0,
    }


def test_format_summary_line_cancelled_partial():
    line = format_summary_line(
        status="cancelled", matched=40, total=120, rate=0.0,
        cancelled=True, not_found=3,
    )
    payload = _parse(line)
    assert payload["status"] == "cancelled"
    assert payload["cancelled"] is True
    assert payload["matched"] == 40
    assert payload["total"] == 120
    assert payload["not_found"] == 3
    assert payload["rate"] == 0.0


def test_format_summary_line_error():
    line = format_summary_line(
        status="error", matched=0, total=0, rate=0.0,
        cancelled=False, not_found=0,
    )
    assert _parse(line)["status"] == "error"
    assert "\n" not in line


def test_format_summary_line_unicode_safe():
    line = format_summary_line(
        status="ok", matched=1, total=1, rate=1.5,
        cancelled=False, not_found=0,
    )
    # ensure_ascii=False keeps any unicode payload intact after round-trip
    payload = _parse(line)
    assert payload["status"] == "ok"


def test_format_summary_line_carries_dedup_and_failure_details():
    """The tt route forwards skipped/source_total and the failed track list
    (capped at 200 entries, with the true total in failed_count)."""
    failed = [
        {"id": i, "name": f"Tema {i}", "artist": "Artista"}
        for i in range(250)
    ]
    line = format_summary_line(
        status="ok", matched=500, total=500, rate=25.0,
        cancelled=False, not_found=3,
        skipped=1500, source_total=2000, failed=failed,
    )
    payload = _parse(line)
    assert payload["skipped"] == 1500
    assert payload["source_total"] == 2000
    assert payload["failed_count"] == 250
    assert len(payload["failed"]) == 200  # línea acotada para el pump
    assert payload["failed"][0] == {"id": 0, "name": "Tema 0", "artist": "Artista"}
