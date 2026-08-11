# -*- coding: utf-8 -*-
"""Chunk C: docstrings honestos, typo, _emit_summary unificado, flags. Script temporal."""

import io

def patch(path, pairs):
    src = io.open(path, encoding="utf-8").read()
    applied = 0
    for old, new in pairs:
        if old not in src:
            print(f"{path}: skip (ya aplicado o ausente): {old[:60]!r}")
            continue
        src = src.replace(old, new, 1)
        applied += 1
    io.open(path, "w", encoding="utf-8", newline="").write(src)
    print(f"{path} OK ({applied} cambios)")

# ---------- 1) formatters.py: emit_summary unificado ----------
patch("src/spotify_to_tidal/cli/formatters.py", [
    ('"""Pretty-printing helpers shared by CLI commands."""\n\nfrom __future__ import annotations\n\nimport json',
     '"""Pretty-printing helpers shared by CLI commands."""\n\nfrom __future__ import annotations\n\nimport json\nimport sys'),
    ('__all__ = [\n    "format_analyze_stats",\n    "format_sync_stats",\n    "format_summary_line",\n]',
     '__all__ = [\n    "format_analyze_stats",\n    "format_sync_stats",\n    "format_summary_line",\n    "emit_summary",\n]'),
    ('    return "SUMMARY " + json.dumps(payload, ensure_ascii=False)',
     '        return "SUMMARY " + json.dumps(payload, ensure_ascii=False)\n\n\ndef emit_summary(stats: dict, elapsed: float, status: str = "ok") -> None:\n    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004).\n\n    Single implementation of the SUMMARY contract shared by every CLI\n    command (the legacy per-command ``_emit_summary`` variants duplicated\n    the same payload shape with subtly different signatures).\n    """\n    matched = stats.get("matched", 0)\n    print(\n        format_summary_line(\n            status=status,\n            matched=matched,\n            total=stats.get("total", 0),\n            rate=matched / elapsed if elapsed else 0.0,\n            cancelled=bool(stats.get("cancelled", False)),\n            not_found=stats.get("not_found", 0),\n        ),\n        file=sys.stderr,\n    )'),
])

# ---------- 2) spotify_sync.py: emit_summary + flag unico ----------
patch("src/spotify_to_tidal/cli/commands/spotify_sync.py", [
    ('from ..formatters import format_summary_line',
     'from ..formatters import emit_summary'),
    ('''def _emit_summary(stats: dict, elapsed: float, status: str = "ok") -> None:
    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004)."""
    print(
        format_summary_line(
            status=status,
            matched=stats["matched"],
            total=stats["total"],
            rate=stats["matched"] / elapsed if elapsed else 0.0,
            cancelled=False,
            not_found=stats["not_found"],
        ),
        file=sys.stderr,
    )


''', ''),
    ('''    start = time.monotonic()
    stats = {"total": 0, "matched": 0, "not_found": 0}
    sync_favorites = False
''', '''    start = time.monotonic()
    stats = {"total": 0, "matched": 0, "not_found": 0}
    # El flag tri-state: explicito (True/False) o el default del config.
    default_favorites = args.sync_favorites is None and config.sync_favorites_default
    sync_favorites = False
'''),
    ('            sync_favorites = args.sync_favorites is None and config.sync_favorites_default',
     '            sync_favorites = default_favorites'),
    ('            sync_favorites = args.sync_favorites is None and config.sync_favorites_default',
     '            sync_favorites = default_favorites'),
    ('        _emit_summary(stats, max(time.monotonic() - start, 1e-9))',
     '        emit_summary(stats, max(time.monotonic() - start, 1e-9))'),
    ('            print(f"Sync failed: {e.code}", file=sys.stderr)\n            _emit_summary(\n                {"total": 0, "matched": 0, "not_found": 0},\n                0.0,\n                status="error",\n            )',
     '            print(f"Sync failed: {e.code}", file=sys.stderr)\n            emit_summary(\n                {"total": 0, "matched": 0, "not_found": 0},\n                0.0,\n                status="error",\n            )'),
    ('            print(f"Sync failed: {e}", file=sys.stderr)\n            _emit_summary(\n                {"total": 0, "matched": 0, "not_found": 0},\n                0.0,\n                status="error",\n            )',
     '            print(f"Sync failed: {e}", file=sys.stderr)\n            emit_summary(\n                {"total": 0, "matched": 0, "not_found": 0},\n                0.0,\n                status="error",\n            )'),
])

# ---------- 3) ytmusic_sync.py: emit_summary + dry-run guard ----------
patch("src/spotify_to_tidal/cli/commands/ytmusic_sync.py", [
    ('from ..formatters import format_analyze_stats, format_summary_line, format_sync_stats',
     'from ..formatters import emit_summary, format_analyze_stats, format_sync_stats'),
    ('''def _emit_summary(stats: dict, elapsed: float, status: str = "ok") -> None:
    """Print exactly one ``SUMMARY <json>`` line on stderr (REQ-004).

    One CLI invocation is one playlist job, so this line carries that
    playlist's own stats (REQ-103 — the UI accumulates per job).
    """
    print(
        format_summary_line(
            status=status,
            matched=stats["matched"],
            total=stats["total"],
            rate=stats["matched"] / elapsed if elapsed else 0.0,
            cancelled=False,
            not_found=stats["not_found"],
        ),
        file=sys.stderr,
    )


''', ''),
    ('''        args = ctx.args
        playlist_id = _resolve_playlist_id(args)
''', '''        args = ctx.args
        if args.ytmusic_dry and args.ytmusic_sync:
            sys.exit("--ytmusic-dry cannot be combined with --ytmusic-sync")
        playlist_id = _resolve_playlist_id(args)
'''),
    ('        _emit_summary(stats, max(time.monotonic() - start, 1e-9))',
     '        emit_summary(stats, max(time.monotonic() - start, 1e-9))'),
    ('            print(f"Sync failed: {e.code}", file=sys.stderr)\n            _emit_summary(',
     '            print(f"Sync failed: {e.code}", file=sys.stderr)\n            emit_summary('),
    ('            print(f"Sync failed: {e}", file=sys.stderr)\n            _emit_summary(',
     '            print(f"Sync failed: {e}", file=sys.stderr)\n            emit_summary('),
])

# ---------- 4) tidal_copy.py: emit_summary ----------
patch("src/spotify_to_tidal/cli/commands/tidal_copy.py", [
    ('from ..formatters import format_summary_line',
     'from ..formatters import emit_summary'),
    ('''def _emit_summary(
    *,
    status: str,
    matched: int,
    total: int,
    rate: float,
    cancelled: bool,
    not_found: int,
) -> None:
    print(
        format_summary_line(
            status=status,
            matched=matched,
            total=total,
            rate=rate,
            cancelled=cancelled,
            not_found=not_found,
        ),
        file=sys.stderr,
    )


''', ''),
    ('''                _emit_summary(
                    status="error",
                    matched=0,
                    total=0,
                    rate=0.0,
                    cancelled=False,
                    not_found=0,
                )
                sys.exit(1)''',
     '''                emit_summary(
                    {"total": 0, "matched": 0, "not_found": 0},
                    0.0,
                    status="error",
                )
                sys.exit(1)'''),
    ('''            _emit_summary(
                status="error", matched=0, total=0, rate=0.0,
                cancelled=False, not_found=0,
            )
            sys.exit(str(e))''',
     '''            emit_summary(
                {"total": 0, "matched": 0, "not_found": 0},
                0.0,
                status="error",
            )
            sys.exit(str(e))'''),
    ('''        _emit_summary(
            status="cancelled" if stats["cancelled"] else "ok",
            matched=stats["matched"],
            total=stats["total"],
            rate=stats["matched"] / elapsed,
            cancelled=stats["cancelled"],
            not_found=stats["not_found"],
        )''',
     '''        emit_summary(
            stats,
            elapsed,
            status="cancelled" if stats["cancelled"] else "ok",
        )'''),
])

# ---------- 5) docstrings + typo ----------
patch("src/spotify_to_tidal/domain/matching/spotify_tidal.py", [
    ('* :func:`test_album_similarity` — used by the album-first search strategy.',
     '* :func:`is_similar_album` — used by the album-first search strategy.'),
    ('''        Both inputs are canonicalised exactly **once** at the top — the
        legacy implementation re-ran ``canonicalize_text`` four+ times on
        the same string per call. The ``lru_cache`` in
        :func:`canonicalize_text` deduplicates across calls anyway, but
        avoiding the function-call overhead also matters when this is
        invoked tens of thousands of times per sync.''',
     '''        Canonicalisation work is memoised via the ``lru_cache`` in
        :func:`canonicalize_text`, so even though each input is
        canonicalised more than once (raw and ``simple()`` variants),
        repeated calls stay O(1) — important when this runs tens of
        thousands of times per sync.'''),
])
patch("src/spotify_to_tidal/services/ytmusic_sync_service.py", [
    ('''        ``track_cache`` and ``failure_cache`` are optional. When provided,
        the analyzer consults them before issuing any Tidal search and
        writes the result back at the end of each track. Passing
        ``None`` for both is equivalent to a no-op (the original
        uncached behaviour) — useful for tests or one-off runs.

        When neither cache is provided, the function falls back to the
        process-wide defaults from :func:`get_default_caches` so the
        CLI gets persistent caching for free.''',
     '''        ``track_cache`` and ``failure_cache`` are optional. When neither
        is provided, the function falls back to the process-wide defaults
        from :func:`get_default_caches` so the CLI gets persistent caching
        for free (passing ``None`` for one of them keeps the default for
        the other; there is no uncached mode).'''),
])
patch("src/spotify_to_tidal/providers/spotify/auth.py", [
    ('"Error opening Spotify sesion; could not get token for username: %s",',
     '"Error opening Spotify session; could not get token for username: %s",'),
    ('"Error opening Spotify sesion; could not get token for username: "\n                "{}".format(config["username"])',
     '"Error opening Spotify session; could not get token for username: "\n                "{}".format(config["username"])'),
])

print("CHUNK C APLICADO")
