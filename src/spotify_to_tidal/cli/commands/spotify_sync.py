"""Spotify → Tidal sync (default ``spotify_to_tidal`` flow)."""

from __future__ import annotations

import logging
import sys
import time

from ...providers.spotify import open_spotify_session
from ...providers.tidal import get_tidal_playlists_by_name, open_tidal_session
from ...domain.models import SyncResult
from ...services import spotify_sync_service as _svc
from ...services.matcher_activation import open_matcher_for_route
from ..formatters import emit_summary

__all__ = ["run_spotify_sync"]

log = logging.getLogger(__name__)

_STATS_KEYS = ("total", "matched", "not_found")


def _add_stats(acc: SyncResult, part: SyncResult | None) -> None:
    """Accumulate a wrapper stats dict into ``acc`` (additive, D2)."""
    if not part:
        return
    for key in _STATS_KEYS:
        acc[key] += part.get(key, 0)


def _run_spotify_sync(ctx) -> None:
    """Run the sync; the public wrapper turns failures into a SUMMARY error line."""
    args = ctx.args
    config = ctx.config

    if not config.spotify:
        sys.exit(
            "config.yml does not contain a 'spotify' section. "
            "Copy example_config.yml and fill in your credentials."
        )

    log.info("Opening Spotify session")
    spotify_session = open_spotify_session(config.spotify)
    log.info("Opening Tidal session")
    tidal_session = open_tidal_session()
    if not tidal_session.check_login():
        sys.exit("Could not connect to Tidal")

    shadow_runner, authority, v2_cache = open_matcher_for_route(
        config, "spotify_to_tidal", tidal_session
    )
    try:
        start = time.monotonic()
        stats: SyncResult = {"total": 0, "matched": 0, "not_found": 0}
        # El flag tri-state: explicito (True/False) o el default del config.
        default_favorites = args.sync_favorites is None and config.sync_favorites_default
        sync_favorites = False

        if args.spotify_playlists:
            # F1b: playlist ids específicos — cada uno mapea a la playlist
            # Tidal del mismo nombre (se crea si falta), como el modo URI.
            tidal_playlists = get_tidal_playlists_by_name(tidal_session)
            pairs = []
            for playlist_id in args.spotify_playlists:
                spotify_playlist = spotify_session.playlist(playlist_id=playlist_id)
                pairs.append(
                    _svc.pick_tidal_playlist_for_spotify_playlist(
                        spotify_playlist, tidal_playlists
                    )
                )
            _add_stats(
                stats,
                _svc.sync_playlists_wrapper(
                    spotify_session,
                    tidal_session,
                    pairs,
                    config,
                    shadow_runner=shadow_runner,
                    authority=authority,
                ),
            )
            sync_favorites = args.sync_favorites is True

        elif args.uri:
            # explicit playlist URI overrides everything else
            spotify_playlist = spotify_session.playlist(args.uri)
            tidal_playlists = get_tidal_playlists_by_name(tidal_session)
            pair = _svc.pick_tidal_playlist_for_spotify_playlist(
                spotify_playlist, tidal_playlists
            )
            _add_stats(
                stats,
                _svc.sync_playlists_wrapper(
                    spotify_session,
                    tidal_session,
                    [pair],
                    config,
                    shadow_runner=shadow_runner,
                    authority=authority,
                ),
            )
            sync_favorites = args.sync_favorites is True

        elif args.sync_favorites:
            sync_favorites = True

        elif config.sync_playlists:
            _add_stats(
                stats,
                _svc.sync_playlists_wrapper(
                    spotify_session,
                    tidal_session,
                    _svc.get_playlists_from_config(spotify_session, tidal_session, config),
                    config,
                    shadow_runner=shadow_runner,
                    authority=authority,
                ),
            )
            sync_favorites = args.sync_favorites is None and config.sync_favorites_default

        else:
            _add_stats(
                stats,
                _svc.sync_playlists_wrapper(
                    spotify_session,
                    tidal_session,
                    _svc.get_user_playlist_mappings(spotify_session, tidal_session, config),
                    config,
                    shadow_runner=shadow_runner,
                    authority=authority,
                ),
            )
            sync_favorites = args.sync_favorites is None and config.sync_favorites_default

        if sync_favorites:
            _add_stats(
                stats,
                _svc.sync_favorites_wrapper(
                    spotify_session,
                    tidal_session,
                    config,
                    shadow_runner=shadow_runner,
                    authority=authority,
                ),
            )

        emit_summary(stats, max(time.monotonic() - start, 1e-9))
    finally:
        if v2_cache is not None:
            v2_cache.close()


def run_spotify_sync(ctx) -> None:
    """Dispatch the user's sync request based on the CLI flags."""
    try:
        _run_spotify_sync(ctx)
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
