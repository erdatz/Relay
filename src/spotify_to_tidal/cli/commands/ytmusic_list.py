"""``--ytmusic-list`` command (no Tidal required)."""

from __future__ import annotations

import sys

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
        marker = "★" if pl["is_liked"] else " "
        print(f"  {marker} {pl['id']:<30s}  {pl['count']:>5d} tracks  {pl['name']}")
