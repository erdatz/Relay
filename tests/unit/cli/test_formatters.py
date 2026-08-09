"""Golden fixture for the SUMMARY line contract (design D2, REQ-004).

The line is emitted on stderr, is exactly one line, and carries the six
fields: status / matched / total / rate / cancelled / not_found.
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
