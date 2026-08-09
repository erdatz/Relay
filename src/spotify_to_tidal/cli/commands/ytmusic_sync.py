"""``--ytmusic-analyze`` / ``--ytmusic-sync`` / ``--ytmusic-liked``."""

from __future__ import annotations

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


def _emit_summary(stats: dict, elapsed: float) -> None:
    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004).

    One CLI invocation is one playlist job, so this line carries that
    playlist's own stats (REQ-103 — the UI accumulates per job).
    """
    print(
        format_summary_line(
            status="ok",
            matched=stats["matched"],
            total=stats["total"],
            rate=stats["matched"] / elapsed,
            cancelled=False,
            not_found=stats["not_found"],
        ),
        file=sys.stderr,
    )


def run_analyze_or_sync(ctx) -> None:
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
