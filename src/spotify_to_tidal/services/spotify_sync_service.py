"""Spotify → Tidal sync service.

The legacy ``sync.py`` mixed matching, sync orchestration, and Tidal
copy flows. Here, only the sync use-cases live:

* :func:`sync_playlist` — one Spotify playlist → one Tidal playlist
* :func:`sync_favorites` — Spotify "Liked Songs" → Tidal favorites
* sync wrappers (sync version of the async coroutines, used by the
  CLI which still wants a simple synchronous call)
* playlist-discovery helpers (CLI uses these to figure out what to sync)
"""

from __future__ import annotations

import asyncio
import logging
import sys
from typing import TYPE_CHECKING, Any, Callable, List, Mapping, Sequence

from tqdm import tqdm

from ..config import AppConfig
from ..domain.exports import write_simple_not_found_log
from ..domain.models import PlaylistRef, SyncResult
from ..domain.matching.track_tokens import from_spotify
from ..domain.matching.spotify_tidal import match
from ..domain.matching.text import canonicalize_text, simple
from ..infrastructure.cache import (
    MatchFailureDatabase,
    TrackMatchCache,
    get_default_caches,
)
from ..infrastructure.rate_limiter import AsyncRateLimiter
from ..infrastructure.retry import repeat_on_request_error
from ..providers.spotify import (
    fetch_favorite_tracks,
    fetch_playlist_tracks,
    fetch_user_playlists,
)
from ..providers.tidal import (
    get_all_favorites,
    get_tidal_playlists_by_name,
    tidal_search,
)
from .pipeline import run_governed_batch
from .protocols import SpotifySession, TidalSession
from .matcher_activation import MatchAuthority
from .shadow_matching import ShadowMatchRunner, track_identity_from_source
from .tidal_destination import (
    dedupe_ids,
    emit_progress,
    load_or_create_playlist,
    rewrite_playlist_contents,
)

if TYPE_CHECKING:
    import spotipy
    import tidalapi

log = logging.getLogger(__name__)

__all__ = [
    # Async core
    "sync_playlist",
    "sync_favorites",
    # Sync wrappers
    "sync_playlists_wrapper",
    "sync_favorites_wrapper",
    # Helpers used by the CLI
    "populate_track_match_cache",
    "get_new_spotify_tracks",
    "get_tracks_for_new_tidal_playlist",
    "search_new_tracks_on_tidal",
    "get_user_playlist_mappings",
    "get_playlists_from_config",
    "pick_tidal_playlist_for_spotify_playlist",
]


# ---------------------------------------------------------------------------
# Track-cache plumbing (used by both playlist + favorites flows)
# ---------------------------------------------------------------------------
def _index_tidal_tracks(
    tidal_tracks: Sequence[tidalapi.Track],
) -> tuple[dict[str, list[tidalapi.Track]], dict[tuple[str, str], list[tidalapi.Track]]]:
    """Build O(1)-lookup indices over Tidal tracks.

    * ``by_isrc``  — ISRC → [tracks]  (ISRC fast path — exact match)
    * ``by_name_artist`` — (canonical-simple-name, canonical-first-artist) → [tracks]

    Only available tracks are indexed (matching the legacy behaviour
    inside ``match()``).
    """
    by_isrc: dict[str, list[tidalapi.Track]] = {}
    by_name_artist: dict[tuple[str, str], list[tidalapi.Track]] = {}
    for t in tidal_tracks:
        if not t.available:
            continue
        isrc = getattr(t, "isrc", None)
        if isrc:
            by_isrc.setdefault(isrc, []).append(t)
        # Use simple+canonicalize so "Song - Remastered" and "Song (Remix)"
        # collide with bare "Song" in the same bucket (false positives are
        # filtered by the strict match() afterwards).
        name_key = canonicalize_text(simple(t.name))
        artist_key = ""
        if t.artists:
            artist_key = canonicalize_text(simple(t.artists[0].name or ""))
        if name_key:
            by_name_artist.setdefault((name_key, artist_key), []).append(t)
    return by_isrc, by_name_artist


def populate_track_match_cache(
    spotify_tracks_: Sequence[dict],
    tidal_tracks_: Sequence[tidalapi.Track],
    track_cache: TrackMatchCache,
) -> None:
    """Seed ``track_cache`` with the existing Spotify↔Tidal pairings.

    Was O(N×M) with list pops; now O(N + M) using ISRC + name/artist
    bucket indices. For each Spotify track we look up at most a handful
    of Tidal candidates (typically 1) and only run the expensive
    :func:`match` on those, instead of iterating the full Tidal list.
    """
    by_isrc, by_name_artist = _index_tidal_tracks(tidal_tracks_)
    # Track which Tidal tracks we already matched so we don't pair the
    # same Tidal track to multiple Spotify tracks (preserves the legacy
    # "first wins" semantics).
    used_tidal_ids: set[int] = set()
    new_pairs: list[tuple[str, int]] = []

    for sp in spotify_tracks_:
        sp_id = sp.get("id")
        if not sp_id:
            continue

        # 1. ISRC fast path — exact equality, no scoring needed.
        sp_isrc = sp.get("external_ids", {}).get("isrc")
        chosen: tidalapi.Track | None = None
        if sp_isrc and sp_isrc in by_isrc:
            for cand in by_isrc[sp_isrc]:
                if cand.id in used_tidal_ids:
                    continue
                if match(cand, sp):
                    chosen = cand
                    break

        # 2. Name+artist bucket — still needs the strict matcher to filter.
        if chosen is None:
            name_key = canonicalize_text(simple(sp.get("name") or ""))
            artist_key = ""
            artists = sp.get("artists") or []
            if artists:
                artist_key = canonicalize_text(simple(artists[0].get("name", "")))
            bucket = by_name_artist.get((name_key, artist_key)) or []
            for cand in bucket:
                if cand.id in used_tidal_ids:
                    continue
                if match(cand, sp):
                    chosen = cand
                    break

        if chosen is not None:
            used_tidal_ids.add(chosen.id)
            new_pairs.append((sp_id, chosen.id))

    if new_pairs:
        track_cache.insert_many(new_pairs)


def get_new_spotify_tracks(
    spotify_tracks: Sequence[dict],
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
) -> List[dict]:
    """Return the Spotify tracks that haven't been seen yet (cache + failures)."""
    out: list[dict] = []
    for track in spotify_tracks:
        if not track["id"]:
            continue
        if track_cache.get(track["id"]) is None and not failure_cache.has_match_failure(
            track["id"]
        ):
            out.append(track)
    return out


def get_tracks_for_new_tidal_playlist(
    spotify_tracks: Sequence[dict],
    track_cache: TrackMatchCache,
) -> List[int]:
    """Return the de-duplicated Tidal ids in the order of the Spotify tracks."""
    output: list[int] = []
    seen: set[int] = set()
    for track in spotify_tracks:
        if not track["id"]:
            continue
        tidal_id = track_cache.get(track["id"])
        if tidal_id is None:
            continue
        if tidal_id in seen:
            artist_names = ", ".join(a["name"] for a in track["artists"])
            print(
                f'Duplicate found: Track "{track["name"]}" by {artist_names} '
                f"will be ignored",
                file=sys.stderr,
            )
        else:
            output.append(tidal_id)
            seen.add(tidal_id)
    return output


# ---------------------------------------------------------------------------
# The actual Tidal search loop
# ---------------------------------------------------------------------------
async def search_new_tracks_on_tidal(
    tidal_session: TidalSession,
    spotify_tracks: Sequence[dict],
    playlist_name: str,
    config: AppConfig,
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
    progress_cb: Callable[[int, int], None] | None = None,
) -> None:
    """Search Tidal for every unseen Spotify track and update ``track_cache``."""
    # Warm the failure cache in a single SELECT — turns N round-trips
    # (one per ``has_match_failure`` call) into one. After this every
    # subsequent ``has_match_failure`` is an O(1) set lookup.
    failure_cache.bulk_load_active()

    tracks_to_search = get_new_spotify_tracks(spotify_tracks, track_cache, failure_cache)
    if not tracks_to_search:
        return

    task_description = (
        f"Searching Tidal for {len(tracks_to_search)}/{len(spotify_tracks)} "
        f"tracks in Spotify playlist '{playlist_name}'"
    )

    bar = None
    if progress_cb is None:
        # Sin callback (CLI interactivo): la barra tqdm actúa como progreso.
        bar = tqdm(total=len(tracks_to_search), desc=task_description)

        def _tqdm_progress(done: int, total: int) -> None:
            bar.n = done
            bar.refresh()

        progress_cb = _tqdm_progress

    # Fan-out gobernado compartido (services.pipeline): mismo contrato
    # PROGRESS (cada 5 + final) que el pipeline legacy.
    results = await run_governed_batch(
        tracks_to_search,
        lambda t, limiter: repeat_on_request_error(
            tidal_search, t, limiter, tidal_session, failure_cache
        ),
        max_concurrency=config.max_concurrency,
        rate_limit=config.rate_limit,
        progress_cb=progress_cb,
    )
    if bar is not None:
        bar.close()

    # Write outcomes to cache + log file
    not_found_lines: list[str] = []
    for idx, spotify_track in enumerate(tracks_to_search):
        result = results[idx]
        if isinstance(result, Exception):
            # Network/auth failure exhausted its retries: report the track
            # as not found for this run, but do NOT write a negative
            # cache entry (the failure may be transient).
            log.error(
                "Search failed for %r: %s",
                spotify_track.get("name"),
                result,
            )
            artist_names = ",".join(
                a.get("name") or "Unknown Artist"
                for a in spotify_track.get("artists", [])
            )
            line = (
                f"{spotify_track['id']}: {artist_names} - "
                f"{spotify_track.get('name') or 'Unknown Track'}"
            )
            not_found_lines.append(line)
            print(f"Could not find the track {line}", file=sys.stderr)
            continue
        hit = result
        if hit:
            track_cache.insert((spotify_track["id"], hit.id))
        else:
            artist_names = ",".join(
                a.get("name") or "Unknown Artist"
                for a in spotify_track.get("artists", [])
            )
            line = (
                f"{spotify_track['id']}: {artist_names} - "
                f"{spotify_track.get('name') or 'Unknown Track'}"
            )
            not_found_lines.append(line)
            print(f"Could not find the track {line}", file=sys.stderr)

    if not_found_lines:
        write_simple_not_found_log(not_found_lines, playlist_name)


async def _observe_spotify_shadow(
    spotify_tracks: Sequence[dict],
    track_cache: TrackMatchCache,
    shadow_runner: ShadowMatchRunner | None,
    *,
    max_concurrency: int,
) -> None:
    """Compare every final legacy outcome without changing it."""
    if shadow_runner is None:
        return

    async def _observe(track: dict, _limiter: AsyncRateLimiter | None) -> None:
        source_id = track.get("id") or ""
        try:
            await shadow_runner.observe(
                source_track=track_identity_from_source(
                    "spotify", track, from_spotify(track)
                ),
                target_provider="tidal",
                legacy_target_id=(track_cache.get(source_id) if source_id else None),
            )
        except Exception:  # noqa: BLE001 — shadow can never affect legacy
            log.warning(
                "Shadow matching failed for spotify:%s",
                source_id,
                exc_info=True,
            )

    await run_governed_batch(
        spotify_tracks,
        _observe,
        max_concurrency=max_concurrency,
    )


async def _match_spotify_v2(
    spotify_tracks: Sequence[dict],
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
    authority: MatchAuthority | None,
    *,
    max_concurrency: int,
) -> None:
    """Decide every track with v2 and record positive facts in the cache.

    In v2 mode the engine's selected id becomes the id written to Tidal;
    positive outcomes are stored in the legacy match cache (shared facts)
    and a v2 negative never touches the legacy failure cache, so rolling
    back to ``legacy`` mode stays clean.
    """
    if authority is None:
        return

    async def _decide(track: dict, _limiter: AsyncRateLimiter | None) -> None:
        source_id = track.get("id") or ""
        try:
            decision = await authority.decide(
                track_identity_from_source("spotify", track, from_spotify(track)),
                "tidal",
            )
            if decision.status in {"exact", "matched"} and decision.selected:
                v2_id = decision.selected.native_id
                if source_id:
                    track_cache.insert((source_id, v2_id))
                    failure_cache.remove_match_failure(source_id)
        except Exception:  # noqa: BLE001 — v2 can never break the run
            log.warning(
                "v2 matching failed for spotify:%s",
                source_id,
                exc_info=True,
            )

    await run_governed_batch(
        spotify_tracks,
        _decide,
        max_concurrency=max_concurrency,
    )


# ---------------------------------------------------------------------------
# Async core
# ---------------------------------------------------------------------------
async def sync_playlist(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    spotify_playlist: dict,
    tidal_playlist: tidalapi.Playlist | None,
    config: AppConfig,
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
    *,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync ``spotify_playlist`` into ``tidal_playlist`` (creating it if needed).

    Returns a stats dict ``{"total", "matched", "not_found"}`` — the
    numbers the CLI turns into its ``SUMMARY`` line (design D2 /
    REQ-004). ``total`` is every source track, ``matched`` the ones
    with a Tidal match (new or previously cached), ``not_found`` the
    rest (newly failed or previously failed).
    """
    spotify_tracks = await repeat_on_request_error(
        fetch_playlist_tracks, spotify_session, spotify_playlist
    )
    if not spotify_tracks:
        return {"total": 0, "matched": 0, "not_found": 0}

    if tidal_playlist is None:
        log.info(
            "No Tidal playlist for '%s' — creating it", spotify_playlist["name"]
        )
    tidal_playlist, old_tidal_tracks = await load_or_create_playlist(
        tidal_session,
        spotify_playlist["name"],
        spotify_playlist["description"],
        tidal_playlist,
    )

    populate_track_match_cache(spotify_tracks, old_tidal_tracks, track_cache)
    if authority is not None:
        await _match_spotify_v2(
            spotify_tracks,
            track_cache,
            failure_cache,
            authority,
            max_concurrency=config.max_concurrency,
        )
    else:
        await search_new_tracks_on_tidal(
            tidal_session,
            spotify_tracks,
            spotify_playlist["name"],
            config,
            track_cache,
            failure_cache,
        )
    if shadow_runner is not None and authority is None:
        await _observe_spotify_shadow(
            spotify_tracks,
            track_cache,
            shadow_runner,
            max_concurrency=config.max_concurrency,
        )
    new_tidal_track_ids = get_tracks_for_new_tidal_playlist(spotify_tracks, track_cache)

    # Diff-based rewrite (non-destructive): add the new tracks and remove
    # the dropped ones in place. The old clear-then-rewrite default could
    # delete previously-synced tracks whenever the order differed or a
    # transient search failure dropped entries from the new list, and a
    # crash between clear and re-add left the playlist empty.
    old_tidal_track_ids = [t.id for t in old_tidal_tracks]
    await rewrite_playlist_contents(
        tidal_playlist, old_tidal_track_ids, new_tidal_track_ids
    )

    matched = sum(
        1
        for t in spotify_tracks
        if t.get("id") and track_cache.get(t["id"]) is not None
    )
    return {
        "total": len(spotify_tracks),
        "matched": matched,
        "not_found": len(spotify_tracks) - matched,
    }


async def sync_favorites(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    config: AppConfig,
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
    *,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync the user's Spotify liked songs into their Tidal favorites.

    Returns the same stats dict contract as :func:`sync_playlist`.
    """
    log.info("Loading favorite tracks from Spotify")
    spotify_tracks = await repeat_on_request_error(fetch_favorite_tracks, spotify_session)

    log.info("Loading existing favorite tracks from Tidal")
    old_tidal_tracks = await get_all_favorites(
        tidal_session.user.favorites, order="DATE"
    )

    populate_track_match_cache(spotify_tracks, old_tidal_tracks, track_cache)
    if authority is not None:
        await _match_spotify_v2(
            spotify_tracks,
            track_cache,
            failure_cache,
            authority,
            max_concurrency=config.max_concurrency,
        )
    else:
        await search_new_tracks_on_tidal(
            tidal_session, spotify_tracks, "Favorites", config, track_cache,
            failure_cache,
            progress_cb=lambda done, total: emit_progress(done, total, 0),
        )
    if shadow_runner is not None and authority is None:
        await _observe_spotify_shadow(
            spotify_tracks,
            track_cache,
            shadow_runner,
            max_concurrency=config.max_concurrency,
        )

    existing_favorite_ids = {t.id for t in old_tidal_tracks}
    new_ids = dedupe_ids(
        [
            match_id
            for spotify_track in spotify_tracks
            if (match_id := track_cache.get(spotify_track["id"]))
        ],
        existing_favorite_ids,
    )

    if new_ids:
        state = {"matched": 0, "not_found": 0}
        bar = tqdm(total=len(new_ids), desc="Adding new tracks to Tidal favorites")

        async def _add_one(tidal_id: int, limiter: AsyncRateLimiter | None) -> None:
            assert limiter is not None
            await limiter.acquire()
            await repeat_on_request_error(
                asyncio.to_thread,
                tidal_session.user.favorites.add_track,
                tidal_id,
            )

        def _on_result(idx: int, result: Any, done: int) -> None:
            if isinstance(result, BaseException):
                # Failed after retries: report and continue; the next
                # run will retry it (not yet in Tidal favorites).
                log.error(
                    "Could not add track %s to Tidal favorites after "
                    "retries: %s",
                    new_ids[idx],
                    result,
                )
                state["not_found"] += 1
            else:
                state["matched"] += 1
            bar.n = done
            bar.refresh()
            if done % 10 == 0 or done == len(new_ids):
                emit_progress(state["matched"], len(new_ids), state["not_found"])

        await run_governed_batch(
            new_ids,
            _add_one,
            max_concurrency=config.max_concurrency,
            rate_limit=config.rate_limit,
            on_result=_on_result,
        )
        bar.close()
    else:
        log.info("No new tracks to add to Tidal favorites")

    matched = sum(
        1
        for t in spotify_tracks
        if t.get("id") and track_cache.get(t["id"]) is not None
    )
    return {
        "total": len(spotify_tracks),
        "matched": matched,
        "not_found": len(spotify_tracks) - matched,
    }


# ---------------------------------------------------------------------------
# Sync wrappers (the CLI calls these — they run the coroutines)
# ---------------------------------------------------------------------------
# Cap for in-flight syncs across playlists. The Tidal search pipeline
# already has its own ``max_concurrency`` rate limiter, so this is only
# a backstop when syncing 50+ playlists in one go.
_CROSS_PLAYLIST_CONCURRENCY = 3


async def _sync_all_playlists(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    playlists: Sequence[PlaylistRef],
    config: AppConfig,
    track_cache: TrackMatchCache,
    failure_cache: MatchFailureDatabase,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync every ``(spotify_playlist, tidal_playlist|None)`` in parallel.

    Returns the aggregated ``{"total", "matched", "not_found"}`` across
    every playlist (additive over the per-playlist stats).
    """
    sem = asyncio.Semaphore(_CROSS_PLAYLIST_CONCURRENCY)

    async def _one(pair: PlaylistRef) -> SyncResult:
        async with sem:
            sp, td = pair
            extra = {}
            if shadow_runner is not None:
                extra["shadow_runner"] = shadow_runner
            if authority is not None:
                extra["authority"] = authority
            return await sync_playlist(
                spotify_session,
                tidal_session,
                sp,
                td,
                config,
                track_cache,
                failure_cache,
                **extra,
            )

    # Progreso en vivo: cada playlist que termina emite el acumulado sobre
    # el total estimado de tracks (el SUMMARY final corrige los números).
    total_estimate = sum(
        (sp.get("tracks") or {}).get("total") or 0 for sp, _ in playlists
    )
    done_pl = 0
    matched_acum = 0
    not_found_acum = 0

    async def _tracked(pair: PlaylistRef) -> SyncResult:
        nonlocal done_pl, matched_acum, not_found_acum
        stats = await _one(pair)
        if isinstance(stats, dict):
            done_pl += 1
            matched_acum += stats.get("matched", 0)
            not_found_acum += stats.get("not_found", 0)
            if total_estimate > 0:
                emit_progress(matched_acum, total_estimate, not_found_acum)
        return stats

    results = await asyncio.gather(
        *(_tracked(p) for p in playlists), return_exceptions=True
    )
    total: SyncResult = {"total": 0, "matched": 0, "not_found": 0}
    for stats in results:
        if isinstance(stats, Exception):
            # Aislar el lote: una playlist fallida no tira abajo las demás.
            log.error("Playlist sync failed: %s", stats)
            continue
        if stats:
            for key in total:
                total[key] += stats.get(key, 0)
    return total


def sync_playlists_wrapper(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    playlists: Sequence[PlaylistRef],
    config: AppConfig,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync every ``(spotify_playlist, tidal_playlist|None)`` in parallel.

    Returns the aggregated ``{"total", "matched", "not_found"}`` stats.
    """
    default_fc, default_tc = get_default_caches()
    tc = track_cache if track_cache is not None else default_tc
    fc = failure_cache if failure_cache is not None else default_fc
    return asyncio.run(
        _sync_all_playlists(
            spotify_session,
            tidal_session,
            playlists,
            config,
            tc,
            fc,
            shadow_runner,
            authority,
        )
    )


def sync_favorites_wrapper(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    config: AppConfig,
    *,
    track_cache: TrackMatchCache | None = None,
    failure_cache: MatchFailureDatabase | None = None,
    shadow_runner: ShadowMatchRunner | None = None,
    authority: MatchAuthority | None = None,
) -> SyncResult:
    """Sync Spotify liked songs into Tidal favorites.

    Returns the ``{"total", "matched", "not_found"}`` stats dict.
    """
    default_fc, default_tc = get_default_caches()
    tc = track_cache if track_cache is not None else default_tc
    fc = failure_cache if failure_cache is not None else default_fc
    return asyncio.run(
        sync_favorites(
            spotify_session,
            tidal_session,
            config,
            tc,
            fc,
            shadow_runner=shadow_runner,
            authority=authority,
        )
    )


# ---------------------------------------------------------------------------
# Playlist discovery
# ---------------------------------------------------------------------------
def pick_tidal_playlist_for_spotify_playlist(
    spotify_playlist: dict,
    tidal_playlists: Mapping[str, tidalapi.Playlist],
) -> PlaylistRef:
    """Pair a Spotify playlist with the Tidal playlist of the same name (or None)."""
    tidal_playlist = tidal_playlists.get(spotify_playlist["name"])
    return (spotify_playlist, tidal_playlist)


def get_user_playlist_mappings(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    config: AppConfig,
) -> list[PlaylistRef]:
    """Return every user-owned Spotify playlist paired with its Tidal twin."""
    spotify_playlists = asyncio.run(
        fetch_user_playlists(spotify_session, excluded_ids=config.excluded_playlists)
    )
    tidal_playlists = get_tidal_playlists_by_name(tidal_session)
    return [
        pick_tidal_playlist_for_spotify_playlist(p, tidal_playlists)
        for p in spotify_playlists
    ]


def get_playlists_from_config(
    spotify_session: SpotifySession,
    tidal_session: TidalSession,
    config: AppConfig,
) -> list[PlaylistRef]:
    """Resolve the ``sync_playlists`` mappings from config.yml."""
    output: list[PlaylistRef] = []
    for item in config.sync_playlists:
        sp_id = item["spotify_id"]
        td_id = item["tidal_id"]
        try:
            spotify_playlist = spotify_session.playlist(playlist_id=sp_id)
        except Exception as e:
            # Re-raise con contexto; el tipo exacto (spotipy.SpotifyException)
            # lo decide el provider, no el service (capa de sesiones).
            print(f"Error getting Spotify playlist {sp_id}", file=sys.stderr)
            raise
        try:
            tidal_playlist = tidal_session.playlist(playlist_id=td_id)
        except Exception as e:
            print(f"Error getting Tidal playlist {td_id}", file=sys.stderr)
            raise
        output.append((spotify_playlist, tidal_playlist))
    return output
