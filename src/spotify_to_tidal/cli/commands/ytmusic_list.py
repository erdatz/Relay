"""``--ytmusic-list`` command (no Tidal required).

Emits one NDJSON ``playlist`` event per line on stdout (the shell parses
it in ``commands.rs``); human text goes to stderr.
"""

from __future__ import annotations

import sys

from ...infrastructure import ndjson
from ...providers.ytmusic import get_user_playlists, open_ytmusic_session

__all__ = ["run_list"]


def run_list(ctx) -> None:
    try:
        yt = open_ytmusic_session(
            ctx.ytmusic_headers,
            user=ctx.ytmusic_user,
            client_id=ctx.ytmusic_client_id,
            client_secret=ctx.ytmusic_client_secret,
        )
    except Exception as e:  # noqa: BLE001
        sys.exit(str(e))

    for pl in get_user_playlists(yt):
        ndjson.emit(
            {
                "type": "playlist",
                "id": pl["id"],
                "count": pl["count"],
                "name": pl["name"],
                "liked": bool(pl["is_liked"]),
            }
        )
