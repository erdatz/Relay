"""``--tidal-copy-playlist`` command (two-account Tidal copy).

Opens the source and target Tidal sessions from their own session files,
copies favorites or a named playlist to the target account, honors the
``.cancel`` sentinel file for graceful cancellation, and exits with
exactly one ``SUMMARY <json>`` line on stderr (design D2 / REQ-004).
"""

from __future__ import annotations

import os
import sys
import time

from ...infrastructure.session_paths import resolve_session_path
from ...providers.tidal import open_tidal_session
from ...services.tidal_copy_service import copy_tidal_playlist_between_accounts_wrapper
from ..formatters import format_summary_line

__all__ = ["CANCEL_SENTINEL", "cancel_requested", "run_tidal_copy"]

CANCEL_SENTINEL = ".cancel"


def cancel_requested() -> bool:
    """True when the ``.cancel`` sentinel file exists in the cwd (D3)."""
    return os.path.exists(CANCEL_SENTINEL)


def _remove_sentinel() -> None:
    try:
        os.remove(CANCEL_SENTINEL)
    except OSError:
        pass


def _emit_summary(
    *,
    status: str,
    matched: int,
    total: int,
    rate: float,
    cancelled: bool,
    not_found: int,
) -> None:
    print(
        format_summary_line(
            status=status,
            matched=matched,
            total=total,
            rate=rate,
            cancelled=cancelled,
            not_found=not_found,
        ),
        file=sys.stderr,
    )


def run_tidal_copy(ctx) -> None:
    args = ctx.args
    source_file = args.tidal_copy_source_file
    target_file = args.tidal_copy_target_file

    # Fail fast on a missing session file: name it and exit non-zero before
    # any OAuth flow can start or hang (SCN-003). The session policy
    # (RELAY_SESSION_DIR) rebases relative paths, so the check must use
    # the same resolution as open_tidal_session below.
    for path in (source_file, target_file):
        if not os.path.exists(resolve_session_path(path)):
            print(
                f"Missing Tidal session file: {path} — "
                "run the source/target account auth first",
                file=sys.stderr,
            )
            _emit_summary(
                status="error",
                matched=0,
                total=0,
                rate=0.0,
                cancelled=False,
                not_found=0,
            )
            sys.exit(1)

    start = time.monotonic()
    try:
        source = open_tidal_session(session_file=source_file)
        target = open_tidal_session(session_file=target_file)
        if not source.check_login() or not target.check_login():
            sys.exit("Could not connect to Tidal — check the session files")
        stats = copy_tidal_playlist_between_accounts_wrapper(
            source,
            target,
            args.tidal_copy_playlist,
            args.tidal_copy_target_name,
            cancel_check=cancel_requested,
        )
    except Exception as e:  # noqa: BLE001
        _emit_summary(
            status="error", matched=0, total=0, rate=0.0,
            cancelled=False, not_found=0,
        )
        sys.exit(str(e))

    elapsed = max(time.monotonic() - start, 1e-9)
    if stats["cancelled"]:
        _remove_sentinel()
    _emit_summary(
        status="cancelled" if stats["cancelled"] else "ok",
        matched=stats["matched"],
        total=stats["total"],
        rate=stats["matched"] / elapsed,
        cancelled=stats["cancelled"],
        not_found=stats["not_found"],
    )
