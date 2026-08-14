"""``--tidal-favorites-to-playlist`` command (no Spotify required).

Copies the user's Tidal favorites into a shareable playlist (created or
updated in place) and emits the ``SUMMARY <json>`` contract (REQ-004)
so the desktop app can render the results screen.
"""

from __future__ import annotations

import sys
import time

from ...providers.tidal import open_tidal_session
from ...services.tidal_export_service import tidal_favorites_to_playlist_wrapper
from ..formatters import emit_summary

__all__ = ["run_export_favorites"]


def _run_export_favorites(ctx) -> None:
    print("Opening Tidal session", file=sys.stderr)
    tidal_session = open_tidal_session()
    if not tidal_session.check_login():
        sys.exit("Could not connect to Tidal")
    start = time.monotonic()
    stats = tidal_favorites_to_playlist_wrapper(
        tidal_session, ctx.args.tidal_favorites_to_playlist
    )
    emit_summary(stats, max(time.monotonic() - start, 1e-9))


def run_export_favorites(ctx) -> None:
    """Export favorites to a shareable playlist; a crash still emits the
    SUMMARY error contract on stderr."""
    try:
        _run_export_favorites(ctx)
    except SystemExit as e:
        if e.code:
            print(f"Export failed: {e.code}", file=sys.stderr)
            emit_summary(
                {"total": 0, "matched": 0, "not_found": 0},
                0.0,
                status="error",
            )
        raise
    except Exception as e:  # noqa: BLE001
        print(f"Export failed: {e}", file=sys.stderr)
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(1)
