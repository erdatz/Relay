"""``--ytmusic-analyze`` / ``--ytmusic-sync`` / ``--ytmusic-liked``."""

from __future__ import annotations

import logging
import sys
import time

from ...providers.tidal import open_tidal_session
from ...providers.ytmusic import LIKED_SONGS_ID, open_ytmusic_session
from ...services.ytmusic_sync_service import (
    analyze_ytmusic_against_tidal,
    sync_ytmusic_to_tidal_wrapper,
)
from ..formatters import format_analyze_stats, format_summary_line, format_sync_stats

__all__ = ["run_analyze_or_sync"]

log = logging.getLogger(__name__)


def _resolve_playlist_id(args) -> str:
    """Parse the playlist identifier coming from any of the YT Music flags."""
    if args.ytmusic_liked:
        return LIKED_SONGS_ID
    raw = args.ytmusic_analyze or args.ytmusic_sync
    if not raw:
        sys.exit("Provide --ytmusic-analyze, --ytmusic-sync, or --ytmusic-liked")
    if "list=" in raw:
        return raw.split("list=", 1)[1].split("&", 1)[0]
    return raw.strip()


def _emit_summary(stats: dict, elapsed: float, status: str = "ok") -> None:
    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004).

    One CLI invocation is one playlist job, so this line carries that
    playlist's own stats (REQ-103 — the UI accumulates per job).
    """
    print(
        format_summary_line(
            status=status,
            matched=stats["matched"],
            total=stats["total"],
            rate=stats["matched"] / elapsed if elapsed else 0.0,
            cancelled=False,
            not_found=stats["not_found"],
        ),
        file=sys.stderr,
    )


def _run_ytmusic_sync(ctx) -> None:
    """Run the analyze/sync job; the public wrapper turns failures into
    a SUMMARY error line."""
    args = ctx.args
    playlist_id = _resolve_playlist_id(args)
    target_name = args.ytmusic_target_name
    output_dir = args.ytmusic_output_dir

    start = time.monotonic()

    print("Opening YouTube Music session")
    try:
        yt = open_ytmusic_session(
            ctx.ytmusic_headers,
            user=ctx.ytmusic_user,
            client_id=ctx.ytmusic_client_id,
            client_secret=ctx.ytmusic_client_secret,
        )
    except Exception as e:  # noqa: BLE001
        sys.exit(str(e))

    print("Opening Tidal session")
    tidal = open_tidal_session()
    if not tidal.check_login():
        sys.exit("Could not connect to Tidal")

    # Dry-run forces analyze-only and skips exports
    if args.ytmusic_dry and not args.ytmusic_sync:
        output_dir = ""

    if args.ytmusic_analyze or (args.ytmusic_dry and not args.ytmusic_sync):
        _, _, stats = analyze_ytmusic_against_tidal(
            yt, tidal, playlist_id, output_dir=output_dir
        )
        print("\n" + format_analyze_stats(stats))
    else:
        # Full sync (analyze + create + add)
        _, _, stats, target = sync_ytmusic_to_tidal_wrapper(
            yt,
            tidal,
            playlist_id,
            target_playlist_name=target_name,
            output_dir=output_dir,
        )
        print("\n" + format_sync_stats(target.name, stats))
        if output_dir:
            print(f"Exports written to: {output_dir}")

    _emit_summary(stats, max(time.monotonic() - start, 1e-9))


def run_analyze_or_sync(ctx) -> None:
    """Dispatch a YT Music analyze/sync job; a crash mid-run still emits
    the SUMMARY error contract on stderr."""
    try:
        _run_ytmusic_sync(ctx)
    except SystemExit as e:
        if e.code:
            # Un fail-fast (config faltante, flags inválidos) también debe
            # emitir el contrato SUMMARY para que la UI no espere en vano.
            print(f"Sync failed: {e.code}", file=sys.stderr)
            _emit_summary(
                {"total": 0, "matched": 0, "not_found": 0},
                0.0,
                status="error",
            )
        raise
    except Exception as e:  # noqa: BLE001
        log.error("Sync failed: %s", e, exc_info=True)
        print(f"Sync failed: {e}", file=sys.stderr)
        _emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(1)
