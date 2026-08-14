"""``--ytmusic-analyze`` / ``--ytmusic-sync`` / ``--ytmusic-liked``."""

from __future__ import annotations

import logging
import sys
import time

from ...config.settings import YtmusicTuning
from ...providers.tidal import open_tidal_session
from ...providers.ytmusic import LIKED_SONGS_ID, open_ytmusic_session
from ...infrastructure.adaptive_request_governor import AdaptiveRequestGovernor
from ...services.matcher_activation import open_matcher_for_route
from ...services.tidal_destination import emit_progress
from ...services.ytmusic_sync_service import (
    analyze_ytmusic_against_tidal,
    sync_ytmusic_to_tidal_wrapper,
)
from ..formatters import emit_summary, format_analyze_stats, format_sync_stats

__all__ = ["run_analyze_or_sync"]

log = logging.getLogger(__name__)


def _progress(done: int, total: int, *_extra) -> None:
    """Adapter from the service's ``(done, total, record)`` callback to the
    shared ``PROGRESS`` emitter (the record is only for the UI preview)."""
    emit_progress(done, total, 0)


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


def _run_ytmusic_sync(ctx) -> None:
    """Run the analyze/sync job; the public wrapper turns failures into
    a SUMMARY error line."""
    args = ctx.args
    if args.ytmusic_dry and args.ytmusic_sync:
        sys.exit("--ytmusic-dry cannot be combined with --ytmusic-sync")
    playlist_id = _resolve_playlist_id(args)
    target_name = args.ytmusic_target_name
    output_dir = args.ytmusic_output_dir

    start = time.monotonic()

    print("Opening YouTube Music session", file=sys.stderr)
    try:
        yt = open_ytmusic_session(
            ctx.ytmusic_headers,
            user=ctx.ytmusic_user,
            client_id=ctx.ytmusic_client_id,
            client_secret=ctx.ytmusic_client_secret,
        )
    except Exception as e:  # noqa: BLE001
        sys.exit(str(e))

    tuning = YtmusicTuning.from_config(ctx.config)
    request_governor = AdaptiveRequestGovernor(
        max_concurrency=tuning.max_concurrency,
        rate_limit=tuning.rate_limit,
    )
    print(
        "Tidal request guard: "
        f"{tuning.max_concurrency} concurrent, {tuning.rate_limit:g} req/s",
        file=sys.stderr,
    )

    try:
        print("Opening Tidal session", file=sys.stderr)
        tidal = open_tidal_session(request_governor=request_governor)
        if not request_governor.call(tidal.check_login):
            sys.exit("Could not connect to Tidal")

        shadow_runner, authority, v2_cache = open_matcher_for_route(
            ctx.config, "ytmusic_to_tidal", tidal
        )
        try:
            # Dry-run forces analyze-only and skips exports
            if args.ytmusic_dry and not args.ytmusic_sync:
                output_dir = ""

            if args.ytmusic_analyze or (args.ytmusic_dry and not args.ytmusic_sync):
                _, _, stats = analyze_ytmusic_against_tidal(
                    yt, tidal, playlist_id, output_dir=output_dir,
                    progress_callback=_progress,
                    request_governor=request_governor,
                    shadow_runner=shadow_runner,
                    authority=authority,
                )
                print("\n" + format_analyze_stats(stats), file=sys.stderr)
            else:
                # Full sync (analyze + create + add)
                _, _, stats, target = sync_ytmusic_to_tidal_wrapper(
                    yt,
                    tidal,
                    playlist_id,
                    target_playlist_name=target_name,
                    output_dir=output_dir,
                    progress_callback=_progress,
                    request_governor=request_governor,
                    shadow_runner=shadow_runner,
                    authority=authority,
                )
                print("\n" + format_sync_stats(target.name, stats), file=sys.stderr)
                if output_dir:
                    print(f"Exports written to: {output_dir}", file=sys.stderr)
        finally:
            if v2_cache is not None:
                v2_cache.close()
    finally:
        guard_stats = request_governor.snapshot()
        print(
            "Tidal request summary: "
            f"{guard_stats['requests']} requests, "
            f"{guard_stats['rate_limited']} rate limits, "
            f"final {guard_stats['current_rate']:g} req/s",
            file=sys.stderr,
        )
    emit_summary(
        stats,
        max(time.monotonic() - start, 1e-9),
        status="error" if stats.get("tidal_unavailable") else "ok",
    )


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
            emit_summary(
                {"total": 0, "matched": 0, "not_found": 0},
                0.0,
                status="error",
            )
        raise
    except Exception as e:  # noqa: BLE001
        log.error("Sync failed: %s", e, exc_info=True)
        print(f"Sync failed: {e}", file=sys.stderr)
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(1)
