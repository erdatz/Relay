"""Re-import a ``songs not found.txt`` file into a Tidal favorites playlist.

This is the modernised replacement for the legacy
``import_not_found_to_erdatz_favorites.py`` standalone script. It:

1. Reads a list of Spotify track ids from ``songs not found.txt``.
2. Re-runs :func:`spotify_to_tidal.providers.tidal.tidal_search` for
   each one (rate-limited with the config's ``max_concurrency`` /
   ``rate_limit`` — still a one-off recovery tool, but it must stay
   under Tidal's HTTP 429 threshold on large libraries).
3. Adds the high-confidence matches to a target Tidal playlist whose
   name can be configured (created when it does not exist yet).

Run with ``spotify_to_tidal_reimport`` after installing the package.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

from tqdm import tqdm

from ..cli.formatters import emit_summary
from ..config import load_config
from ..domain.matching.spotify_tidal import is_high_confidence_match, match_confidence
from ..infrastructure.cache import get_default_caches
from ..infrastructure.rate_limiter import AsyncRateLimiter
from ..providers.spotify import open_spotify_session
from ..providers.tidal import (
    add_multiple_tracks_to_playlist,
    get_all_playlists,
    get_all_playlist_tracks,
    open_tidal_session,
    tidal_search,
)

DEFAULT_NOT_FOUND_FILE = "songs not found.txt"
DEFAULT_LOG_FILE = "erdatz_favorites_import.log"
DEFAULT_PLAYLIST_NAMES = ("Erdatz Favorites", "Erdtz Favorites")


def _log_factory(log_path: Path):
    def log(message: str) -> None:
        print(message, file=sys.stderr, flush=True)
        with log_path.open("a", encoding="utf-8") as f:
            f.write(message + "\n")

    return log


def _load_track_ids(path: Path) -> list[str]:
    """Parse the ``songs not found.txt`` lines into a list of unique Spotify ids."""
    lines = path.read_text(encoding="utf-8").splitlines()
    track_ids: list[str] = []
    for line in lines:
        if (
            ": " in line
            and not line.startswith("=")
            and not line.startswith("Playlist:")
        ):
            spotify_id = line.split(": ", 1)[0].strip()
            if len(spotify_id) == 22:
                track_ids.append(spotify_id)
    seen: set[str] = set()
    return [x for x in track_ids if not (x in seen or seen.add(x))]


async def _async_main(args: argparse.Namespace) -> int:
    log_path = Path(args.log)
    log_path.write_text("", encoding="utf-8")
    log = _log_factory(log_path)

    try:
        config = load_config(args.config)
    except ValueError as e:
        # Config rota: fail-fast con mensaje claro y SUMMARY error.
        log(f"ERROR: {e}")
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        return 1
    if not config.spotify:
        log("ERROR: config.yml has no 'spotify' section.")
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        return 1

    log("Opening Spotify session")
    start = time.monotonic()
    spotify = open_spotify_session(config.spotify)
    log("Opening Tidal session")
    tidal = open_tidal_session()

    not_found_path = Path(args.input)
    if not not_found_path.exists():
        log(f"ERROR: input file not found: {not_found_path}")
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        return 1

    track_ids = _load_track_ids(not_found_path)
    log(f"Tracks to inspect from {not_found_path.name}: {len(track_ids)}")

    failure_cache, _ = get_default_caches()
    limiter = AsyncRateLimiter(
        max_concurrency=config.max_concurrency, rate_limit=config.rate_limit
    )

    recovered: list = []
    unresolved = 0
    errors = 0

    async with limiter.run():
        for spotify_id in tqdm(track_ids, desc="Re-checking songs not found"):
            try:
                spotify_track = spotify.track(spotify_id)
                candidate = await tidal_search(
                    spotify_track, limiter, tidal, failure_cache
                )
                if candidate and is_high_confidence_match(candidate, spotify_track):
                    score, details = match_confidence(candidate, spotify_track)
                    recovered.append((spotify_track, candidate, score, details))
                    artists = ", ".join(a["name"] for a in spotify_track["artists"])
                    log(
                        f"FOUND | {spotify_id} | {artists} - {spotify_track['name']} "
                        f"=> {candidate.name} | score={score:.3f}"
                    )
                else:
                    unresolved += 1
            except Exception as e:  # noqa: BLE001
                errors += 1
                log(f"ERROR | {spotify_id} | {e}")

    log(
        f"Summary: recovered={len(recovered)} unresolved={unresolved} errors={errors}"
    )

    playlists = await get_all_playlists(tidal.user)
    target = None
    preferred = list(args.playlist) if args.playlist else list(DEFAULT_PLAYLIST_NAMES)
    for name in preferred:
        target = next((p for p in playlists if p.name == name), None)
        if target:
            break

    if target is None:
        # Create the destination playlist instead of giving up: the desktop
        # app reimport flow asks for a target name and the playlist may not
        # exist yet on the account.
        target_name = preferred[0]
        log(f"Target playlist not found — creating '{target_name}'")
        target = await asyncio.to_thread(
            tidal.user.create_playlist,
            target_name,
            "Recovered tracks from 'songs not found' reimport",
        )

    existing_tracks = await get_all_playlist_tracks(target)
    existing_ids = {t.id for t in existing_tracks}
    new_ids: list = []
    for _s, t, _score, _details in recovered:
        if t.id not in existing_ids and t.id not in new_ids:
            new_ids.append(t.id)

    log(f"Target playlist: {target.name}")
    log(f"Existing tracks in target: {len(existing_ids)}")
    log(f"New high-confidence recovered tracks to add: {len(new_ids)}")

    if new_ids:
        add_multiple_tracks_to_playlist(target, new_ids)
        log("Import completed.")
    else:
        log("Nothing to add.")

    # SUMMARY contract (design D2 / REQ-004): one line on stderr consumed by
    # the desktop app results screen.
    emit_summary(
        {
            "total": len(track_ids),
            "matched": len(recovered),
            "not_found": unresolved + errors,
        },
        elapsed=time.monotonic() - start,
    )
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="spotify_to_tidal_reimport",
        description=(
            "Re-check the Spotify ids inside a 'songs not found.txt' file "
            "and add high-confidence matches to a target Tidal playlist."
        ),
    )
    parser.add_argument("--config", default="config.yml")
    parser.add_argument("--input", default=DEFAULT_NOT_FOUND_FILE)
    parser.add_argument("--log", default=DEFAULT_LOG_FILE)
    parser.add_argument(
        "--playlist",
        action="append",
        help=(
            "target Tidal playlist name (can be passed multiple times to try "
            "fallbacks in order; default tries 'Erdatz Favorites' then 'Erdtz Favorites')"
        ),
    )
    args = parser.parse_args()
    try:
        code = asyncio.run(_async_main(args))
    except Exception as e:  # noqa: BLE001
        # Un fallo inesperado (p.ej. sesión inválida al crear la playlist
        # destino) también debe emitir el contrato SUMMARY para que la
        # app de escritorio no quede esperando en vano.
        print(f"Reimport failed: {e}", file=sys.stderr)
        emit_summary(
            {"total": 0, "matched": 0, "not_found": 0},
            0.0,
            status="error",
        )
        raise SystemExit(1)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
