"""``--spotify-list`` command (list the current user's Spotify playlists).

Opens a Spotify session from the config and emits every playlist owned by
the user as one NDJSON ``playlist`` event per line on stdout — the shell
parses it in ``commands.rs`` (design D7). No Tidal session is required:
the listing only reads Spotify.
"""

from __future__ import annotations

import asyncio
import sys

from ...config import AppConfig
from ...infrastructure import ndjson
from ...providers.spotify import fetch_user_playlists, open_spotify_session

__all__ = ["run_list"]


def run_list(ctx) -> None:
    """Emit every playlist owned by the current user, one NDJSON line each."""
    config: AppConfig = ctx.config
    if not config.spotify:
        sys.exit(
            "config.yml does not contain a 'spotify' section. "
            "Copy example_config.yml and fill in your credentials."
        )

    try:
        spotify = open_spotify_session(config.spotify)
    except Exception as e:  # noqa: BLE001
        sys.exit(str(e))

    playlists = asyncio.run(
        fetch_user_playlists(spotify, excluded_ids=config.excluded_playlists)
    )
    for pl in playlists:
        count = (pl.get("tracks") or {}).get("total") or 0
        ndjson.emit(
            {"type": "playlist", "id": pl["id"], "count": count, "name": pl["name"]}
        )
