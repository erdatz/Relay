"""``--spotify-list`` command (list the current user's Spotify playlists).

Opens a Spotify session from the config (or from an explicit token cache
file with ``--spotify-cache-file`` — the per-account sessions of the
Spotify → Spotify route use this) and emits every playlist owned by the
user as one NDJSON ``playlist`` event per line on stdout — the shell
parses it in ``commands.rs`` (design D7). With ``--include-liked`` the
Liked Songs pseudo-playlist is emitted first as a ``favorites`` event
(same shape as the Tidal listing). No Tidal session is required.
"""

from __future__ import annotations

import asyncio
import sys

from ...config import AppConfig
from ...infrastructure import ndjson
from ...providers.spotify import fetch_user_playlists, open_spotify_session

__all__ = ["run_list"]

# Display label of the favorites pseudo-playlist (UI strings are Spanish).
FAVORITES_LABEL = "Mis favoritos"


def run_list(ctx) -> None:
    """Emit every playlist owned by the current user, one NDJSON line each."""
    config: AppConfig = ctx.config
    if not config.spotify:
        sys.exit(
            "config.yml does not contain a 'spotify' section. "
            "Copy example_config.yml and fill in your credentials."
        )

    try:
        spotify = open_spotify_session(
            config.spotify, cache_file=ctx.args.spotify_cache_file
        )
    except Exception as e:  # noqa: BLE001
        sys.exit(str(e))

    if ctx.args.include_liked:
        total = (spotify.current_user_saved_tracks(limit=1) or {}).get("total") or 0
        ndjson.emit({"type": "favorites", "count": total, "name": FAVORITES_LABEL})

    playlists = asyncio.run(
        fetch_user_playlists(spotify, excluded_ids=config.excluded_playlists)
    )
    for pl in playlists:
        count = (pl.get("tracks") or {}).get("total") or 0
        ndjson.emit(
            {"type": "playlist", "id": pl["id"], "count": count, "name": pl["name"]}
        )
