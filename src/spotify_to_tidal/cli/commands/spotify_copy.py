"""``--spotify-copy-playlist`` command (two-account Spotify copy).

Opens the source and target Spotify sessions from their own cache files
(``.cache-spotify-source`` / ``.cache-spotify-target`` by default),
copies the favorites (``Liked Songs`` sentinel) or a playlist by id to
the target account — either into an existing playlist
(``--spotify-copy-target-existing``) or into a playlist resolved by
name (``--spotify-copy-target-name``, reused or created) — honors the
``.cancel`` sentinel file for graceful cancellation, and exits with
exactly one ``SUMMARY <json>`` line on stdout (design D2 / REQ-004).
"""

from __future__ import annotations

import os
import sys
import time

from ...infrastructure.session_paths import resolve_session_path
from ...providers.spotify import open_spotify_session
from ...services.spotify_copy_service import (
    copy_spotify_playlist_between_accounts_wrapper,
)
from ..formatters import emit_summary
from .tidal_copy import CANCEL_SENTINEL, cancel_requested

__all__ = ["run_spotify_copy"]


def _remove_sentinel() -> None:
    try:
        os.remove(CANCEL_SENTINEL)
    except OSError:
        pass


def run_spotify_copy(ctx) -> None:
    args = ctx.args
    source_file = args.spotify_copy_source_file
    target_file = args.spotify_copy_target_file

    # Fail fast on a missing session file: name it and exit non-zero before
    # any OAuth flow can start or hang (same policy as --tidal-copy-playlist).
    for path in (source_file, target_file):
        if not os.path.exists(resolve_session_path(path)):
            print(
                f"Missing Spotify session file: {path} — "
                "run the source/target account auth first",
                file=sys.stderr,
            )
            emit_summary(
                {"total": 0, "matched": 0, "not_found": 0},
                0.0,
                status="error",
            )
            sys.exit(1)

    config_spotify = ctx.config.spotify
    if not config_spotify:
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(
            "config.yml does not contain a 'spotify' section. "
            "Copy example_config.yml and fill in your credentials."
        )

    start = time.monotonic()
    try:
        source = open_spotify_session(config_spotify, cache_file=source_file)
        target = open_spotify_session(config_spotify, cache_file=target_file)
        stats = copy_spotify_playlist_between_accounts_wrapper(
            source,
            target,
            args.spotify_copy_playlist,
            target_mode=(
                "existing" if args.spotify_copy_target_existing else "new"
            ),
            target_name=args.spotify_copy_target_name,
            target_id=args.spotify_copy_target_existing,
            cancel_check=cancel_requested,
        )
    except Exception as e:  # noqa: BLE001
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(str(e))

    elapsed = max(time.monotonic() - start, 1e-9)
    if stats["cancelled"]:
        _remove_sentinel()
    emit_summary(
        stats,
        elapsed,
        status="cancelled" if stats["cancelled"] else "ok",
    )
