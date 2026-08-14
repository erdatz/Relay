"""``--tidal-list-playlists`` command (list the playlists of one Tidal account).

Opens a single Tidal session from its session file (``--tidal-session-file``)
and emits every copyable source of that account as NDJSON on stdout, one
event per line — the shell parses it in ``commands.rs`` (design D7):

* the favorites pseudo-playlist first: ``{"type": "favorites", ...}``
* then every user playlist: ``{"type": "playlist", ...}``

Fails fast (exit 1) when the session file is missing — the same wording as
``--tidal-copy-playlist`` — and exits non-zero with a stderr message when the
session is not logged in or the listing fails.
"""

from __future__ import annotations

import asyncio
import os
import sys

from ...infrastructure import ndjson
from ...infrastructure.session_paths import resolve_session_path
from ...providers.tidal import (
    get_all_favorites,
    get_all_playlists,
    open_tidal_session,
)
from ..formatters import emit_summary

__all__ = ["run_list"]

# Display label of the favorites pseudo-playlist (UI strings are Spanish).
FAVORITES_LABEL = "Mis favoritos"


def run_list(ctx) -> None:
    args = ctx.args
    session_file = args.tidal_list_session_file

    # Fail fast on a missing session file: name it and exit non-zero before
    # any OAuth flow can start or hang (same policy as run_tidal_copy).
    if not os.path.exists(resolve_session_path(session_file)):
        print(
            f"Missing Tidal session file: {session_file} — "
            "run the source/target account auth first",
            file=sys.stderr,
        )
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(1)

    try:
        session = open_tidal_session(session_file=session_file)
        if not session.check_login():
            sys.exit("Could not connect to Tidal — check the session files")
        favorites = asyncio.run(
            get_all_favorites(session.user.favorites, order="DATE")
        )
        playlists = asyncio.run(get_all_playlists(session.user))
    except Exception as e:  # noqa: BLE001
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        sys.exit(str(e))

    ndjson.emit(
        {"type": "favorites", "count": len(favorites), "name": FAVORITES_LABEL}
    )
    for pl in playlists:
        # num_tracks < 0 or None means "unknown" in the Tidal API; print 0
        # instead (a bare > 0 would raise TypeError on None).
        count = max(pl.num_tracks or 0, 0)
        ndjson.emit({"type": "playlist", "id": pl.id, "count": count, "name": pl.name})
