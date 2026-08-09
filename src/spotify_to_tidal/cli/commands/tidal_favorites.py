"""``--tidal-favorites-to-playlist`` command (no Spotify required)."""

from __future__ import annotations

import sys

from ...providers.tidal import open_tidal_session
from ...services.tidal_export_service import tidal_favorites_to_playlist_wrapper

__all__ = ["run_export_favorites"]


def run_export_favorites(ctx) -> None:
    print("Opening Tidal session")
    tidal_session = open_tidal_session()
    if not tidal_session.check_login():
        sys.exit("Could not connect to Tidal")
    tidal_favorites_to_playlist_wrapper(
        tidal_session, ctx.args.tidal_favorites_to_playlist
    )
