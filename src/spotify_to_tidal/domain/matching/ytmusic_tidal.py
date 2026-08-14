"""YouTube Music → Tidal matching.

Pure scoring algorithm + query helpers. Score above
:data:`SCORE_THRESHOLD` is considered a high-confidence match.

The scoring was originally adopted from ``marloendothermal406/spotify-ytmusic-tools``
(June 2026) and tuned for precision over recall.

Performance
-----------
Each Tidal candidate goes through :func:`score_candidate`. The naive
implementation re-tokenises the YT side (title, artists) for every
candidate, which is wasteful when a single YT track is compared
against 30+ Tidal candidates per multi-query search. The two-step API
solves this:

* :func:`build_yt_context` — derive the YT-side tokens **once** per
  source track.
* :func:`score_candidate_with_context` — score one Tidal candidate
  using a pre-computed context.

The legacy :func:`score_candidate` is kept as a thin wrapper for
backwards compatibility (and for the test suite that doesn't care
about throughput).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .config import DEFAULT_MATCHING_CONFIG
from .junk_filter import contains_any_junk
from .text import norm_tokens

__all__ = [
    "SCORE_THRESHOLD",
    "YtTrackContext",
    "TidalCandidateTokens",
    "build_yt_context",
    "build_tidal_candidate_tokens",
    "clean_title_for_search",
    "clean_artist_prefix_from_title",
    "score_candidate",
    "score_candidate_with_context",
    "build_query_set",
]


# Minimum score for a candidate to be considered a match. Tuned
# conservatively to favour precision over recall; a playlist with many
# "weird" tracks will land in the not-found list rather than be silently
# mismatched. Tunable via ``MatchingConfig.yt_score_threshold``.
SCORE_THRESHOLD: float = DEFAULT_MATCHING_CONFIG.yt_score_threshold

_VERSION_KEYWORDS = (
    "feat|ft|featuring|with|official|video|audio|lyrics|lyric|hd|4k|mv|"
    "music video|extended|radio|club|dub|acoustic|vip|instrumental|vocal|"
    "remix|mix|edit|version|cover"
)
_PAREN_RE = re.compile(rf"\([^)]*\b(?:{_VERSION_KEYWORDS})\b[^)]*\)", re.IGNORECASE)
_BRACKET_RE = re.compile(rf"\[[^\]]*\b(?:{_VERSION_KEYWORDS})\b[^\]]*\]", re.IGNORECASE)
_EMPTY_PARENS = re.compile(r"\(\s*\)")
_EMPTY_BRACKETS = re.compile(r"\[\s*\]")
_MULTI_WS = re.compile(r"\s+")
# String-based split is ~2x faster than the equivalent regex split
# (.split is implemented in C and there's no per-call regex overhead).
# Order matters: longer separators first so the em-dash doesn't lose
# to the ASCII hyphen.
_DASH_SEPARATORS: tuple[str, ...] = (" — ", " - ", " ~ ", " : ")
_VERSION_TERMS = (
    "extended", "remix", "edit", "radio", "club", "dub", "acoustic",
    "vip", "instrumental", "live", "original",
)
_VERSION_HEAVY_PENALTY = {"remix", "live", "instrumental", "acoustic", "cover", "karaoke"}
_VERSION_LIGHT_SKIP = {"original", "edit"}


def clean_title_for_search(title: str) -> str:
    """Strip ``(feat. …)`` / ``[Official Audio]`` / similar annotations."""
    if not title:
        return ""
    t = title.strip()
    t = _PAREN_RE.sub("", t)
    t = _BRACKET_RE.sub("", t)
    t = _EMPTY_PARENS.sub("", t)
    t = _EMPTY_BRACKETS.sub("", t)
    t = _MULTI_WS.sub(" ", t).strip()
    t = t.rstrip(" -_~—")
    if len(t) < 2:
        return title
    return t


def clean_artist_prefix_from_title(title: str, artists: list[str]) -> str:
    """Strip ``Artist - `` prefixes (and a few common combinations)."""
    if not title or not artists:
        return title
    t = title.lower()
    artists_clean = [a.lower() for a in artists if a]
    for art in artists_clean:
        if t.startswith(art):
            title = title[len(art):].strip().lstrip("-_:—~ ")
            t = title.lower()
    if len(artists_clean) >= 2:
        combos = [
            f"{artists_clean[0]} & {artists_clean[1]}",
            f"{artists_clean[0]} and {artists_clean[1]}",
            f"{artists_clean[0]} x {artists_clean[1]}",
            f"{artists_clean[0]}, {artists_clean[1]}",
        ]
        for c in combos:
            if t.startswith(c):
                title = title[len(c):].strip().lstrip("-_:—~ ")
                t = title.lower()
    return title


# ---------------------------------------------------------------------------
# Pre-computed YT context (used by the scorer)
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class YtTrackContext:
    """All YT-side tokens / lowercased strings the scorer needs.

    Built **once** per YT track via :func:`build_yt_context` and reused
    for every Tidal candidate. This eliminates the dominant CPU cost
    of the YT→Tidal pipeline (re-tokenising the same source title
    hundreds of times in a single multi-query search).
    """

    title: str
    title_lower: str
    artists_clean: tuple[str, ...]      # already lower-cased
    artists_joined_lower: str
    duration_ms: int
    core_title: str
    core_title_tokens: tuple[str, ...]
    title_tokens_set: frozenset[str]
    artist_tokens_set: frozenset[str]
    artist_token_sets: tuple[frozenset[str], ...]  # per-artist token sets
    title_has_instrumental: bool
    title_has_live: bool
    version_flags: dict[str, bool]      # term → present?


def build_yt_context(
    yt_title: str, yt_artists: list[str], yt_duration_ms: int = 0
) -> YtTrackContext:
    """Pre-compute everything :func:`score_candidate_with_context` reuses."""
    yt_title_l = (yt_title or "").lower()
    yt_artists_clean = tuple(a.lower() for a in (yt_artists or []) if a)
    yt_artist_joined = " ".join(yt_artists_clean)

    yt_clean_title = clean_title_for_search(yt_title_l)
    yt_core_title = clean_artist_prefix_from_title(
        yt_clean_title, list(yt_artists_clean)
    )

    title_tokens = tuple(norm_tokens(yt_core_title))
    artist_tokens = tuple(norm_tokens(yt_artist_joined))

    per_artist_sets = tuple(
        frozenset(norm_tokens(a)) for a in yt_artists_clean
    )

    title_tokens_lc = frozenset(norm_tokens(yt_title_l))

    return YtTrackContext(
        title=yt_title or "",
        title_lower=yt_title_l,
        artists_clean=yt_artists_clean,
        artists_joined_lower=yt_artist_joined,
        duration_ms=int(yt_duration_ms or 0),
        core_title=yt_core_title,
        core_title_tokens=title_tokens,
        title_tokens_set=title_tokens_lc,
        artist_tokens_set=frozenset(artist_tokens),
        artist_token_sets=per_artist_sets,
        title_has_instrumental="instrumental" in yt_title_l,
        title_has_live="live" in yt_title_l,
        version_flags={term: term in yt_title_l for term in _VERSION_TERMS},
    )


# ---------------------------------------------------------------------------
# Pre-computed Tidal-side tokens (used by the scorer)
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class TidalCandidateTokens:
    """Cached tokenisation of a Tidal candidate.

    Built **once per candidate** by :func:`build_tidal_candidate_tokens`
    and passed to :func:`score_candidate_with_context`. The legacy
    single-arg scorer reconstructs these on every call — a non-trivial
    cost when one YT track is scored against 30+ Tidal candidates
    (each needing ``norm_tokens`` on the title, the joined artists,
    and each individual artist).
    """

    title: str
    title_lower: str
    artists_list: tuple[str, ...]
    artists_joined_lower: str
    artists_tokens_set: frozenset[str]
    per_artist_token_sets: tuple[frozenset[str], ...]
    clean_title: str
    core_title: str
    version_lower: str
    duration_ms: int
    has_instrumental: bool
    has_live: bool
    version_flags: dict[str, bool]


def build_tidal_candidate_tokens(tidal_track: Any) -> TidalCandidateTokens:
    """Materialise every Tidal-side string the scorer needs.

    The tidalapi object model is ``tidal_track.name`` + ``.artists``
    (a list of ``Artist`` objects with ``.name``) — the older
    ``tidal_track.artist`` (singular) is also handled for back-compat.
    """
    title = getattr(tidal_track, "name", "") or ""
    title_lower = title.lower()

    artists_list: list[str] = []
    if getattr(tidal_track, "artists", None):
        artists_list = [a.name for a in tidal_track.artists if a.name]
    elif getattr(tidal_track, "artist", None) and tidal_track.artist.name:
        artists_list = [tidal_track.artist.name]
    artists_list_lower = [a.lower() for a in artists_list]
    artists_joined_lower = " ".join(artists_list_lower)

    clean = clean_title_for_search(title_lower)
    core = clean_artist_prefix_from_title(clean, artists_list_lower)

    version = getattr(tidal_track, "version", None)
    version_lower = version.lower() if isinstance(version, str) else ""

    duration = getattr(tidal_track, "duration", None)
    duration_ms = int(duration * 1000) if duration else 0

    return TidalCandidateTokens(
        title=title,
        title_lower=title_lower,
        artists_list=tuple(artists_list),
        artists_joined_lower=artists_joined_lower,
        artists_tokens_set=frozenset(norm_tokens(artists_joined_lower)),
        per_artist_token_sets=tuple(
            frozenset(norm_tokens(a)) for a in artists_list_lower
        ),
        clean_title=clean,
        core_title=core,
        version_lower=version_lower,
        duration_ms=duration_ms,
        has_instrumental="instrumental" in title_lower,
        has_live="live" in title_lower,
        version_flags={term: term in title_lower for term in _VERSION_TERMS},
    )


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------
def score_candidate_with_context(
    tidal_track: Any, ctx: YtTrackContext
) -> float:
    """Score a Tidal candidate. Backwards-compat wrapper.

    Builds a fresh :class:`TidalCandidateTokens` for each call. For the
    hot path (one YT track vs many candidates), prefer
    :func:`score_candidate_with_tokens` and build the tokens once.
    """
    if tidal_track is None:
        return float("-inf")
    return score_candidate_with_tokens(
        build_tidal_candidate_tokens(tidal_track), ctx
    )


def score_candidate_with_tokens(
    td: TidalCandidateTokens, ctx: YtTrackContext
) -> float:
    """Score using pre-built Tidal tokens. Hot-path variant.

    The tidal-side string work (lower-casing, norm_tokens on artists,
    clean_title, core_title, version flagging) is amortised across
    candidates when callers build the tokens once and reuse them.
    """
    t_title = td.title_lower
    t_artists_list = list(td.artists_list)
    t_artists_str = td.artists_joined_lower

    score = 0.0

    # 1. Core-title exact match (huge bonus)
    if ctx.core_title == td.core_title and len(ctx.core_title) > 2:
        score += 8.0

    # 2. Title-token overlap
    for tok in ctx.core_title_tokens:
        if tok in td.core_title:
            score += 3.0
        elif tok in t_artists_str:
            score += 1.0

    # 3. Artist-token overlap (with cross-match into title)
    for tok in ctx.artist_tokens_set:
        if tok in td.artists_tokens_set:
            score += 4.0
        elif tok in t_title:
            score += 1.5
    for t_art_toks in td.per_artist_token_sets:
        if t_art_toks and t_art_toks.issubset(ctx.title_tokens_set):
            score += 4.0

    # 4. Overlap verification (anti-karaoke / anti-cover hijack)
    artist_overlap = False
    for yt_set in ctx.artist_token_sets:
        if not yt_set:
            continue
        if any(yt_set & t_art_toks for t_art_toks in td.per_artist_token_sets):
            artist_overlap = True
            break
    if not artist_overlap:
        for t_art_toks in td.per_artist_token_sets:
            if t_art_toks and t_art_toks.issubset(ctx.title_tokens_set):
                artist_overlap = True
                break
    if not artist_overlap and ctx.artists_clean:
        score -= 15.0

    # 5. Duration
    if ctx.duration_ms > 0 and td.duration_ms > 0:
        diff_ms = abs(td.duration_ms - ctx.duration_ms)
        if diff_ms < 5000:
            score += 6.0
        elif diff_ms < 15000:
            score += 3.0
        elif diff_ms < 45000:
            score += 1.0
        else:
            score -= min(8.0, diff_ms / 10000.0)

    # 6. Junk / cover patterns in candidate metadata. Single concatenated
    # scan over title + artists (saves one .lower() pass + a redundant
    # any() over the pattern list).
    if contains_any_junk(t_title, t_artists_str):
        score -= 10.0

    # 7. Version / mix asymmetric penalties
    for term, yt_has in ctx.version_flags.items():
        t_has = (
            term in t_title
            or term in t_artists_str
            or (td.version_lower and term in td.version_lower)
        )
        if yt_has and t_has:
            score += 3.0
        elif yt_has and not t_has:
            score -= 3.0
        elif not yt_has and t_has:
            if term in _VERSION_HEAVY_PENALTY:
                score -= 8.0
            elif term not in _VERSION_LIGHT_SKIP:
                score -= 2.0

    if ctx.title_has_instrumental and not td.has_instrumental:
        score -= 3.0
    if ctx.title_has_live and not td.has_live and "live" not in t_artists_str:
        score -= 2.0

    return score


def score_candidate(
    tidal_track: Any,
    yt_title: str,
    yt_artists: list[str],
    yt_duration_ms: int = 0,
) -> float:
    """Backwards-compatible wrapper around :func:`score_candidate_with_context`.

    Builds a fresh :class:`YtTrackContext` on every call; prefer the
    two-step API when scoring many candidates against the same YT
    source track.
    """
    if tidal_track is None:
        return float("-inf")
    ctx = build_yt_context(yt_title, yt_artists, yt_duration_ms)
    return score_candidate_with_context(tidal_track, ctx)


# ---------------------------------------------------------------------------
# Query construction
# ---------------------------------------------------------------------------
def build_query_set(yt_title: str, yt_artists: list[str]) -> list[str]:
    """Return the prioritised query strings used by the multi-pass search.

    Pure function — callers issue the actual Tidal searches.
    """
    if not yt_artists:
        yt_artists = [""]
    primary_artist = yt_artists[0]
    clean_title = clean_title_for_search(yt_title)
    clean_title_no_artist = clean_artist_prefix_from_title(clean_title, yt_artists)

    queries: list[str] = []

    def add(q: str) -> None:
        q = q.strip()
        if q and q not in queries:
            queries.append(q)

    add(f"{clean_title_no_artist} {primary_artist}")
    add(f"{clean_title} {primary_artist}")
    add(f"{yt_title} {primary_artist}")

    # "Artist - Title" split (string-based, faster than regex)
    dash_match: list[str] = [yt_title]
    for sep in _DASH_SEPARATORS:
        if sep in yt_title:
            dash_match = yt_title.split(sep, 1)
            break
    if len(dash_match) == 2:
        title_artist, title_track = dash_match[0], dash_match[1]
        clean_title_artist = clean_title_for_search(title_artist)
        clean_title_track = clean_title_for_search(title_track)
        clean_title_track_no_artist = clean_artist_prefix_from_title(
            clean_title_track, [title_artist]
        )
        add(f"{clean_title_track_no_artist} {clean_title_artist}")
        add(f"{clean_title_track} {clean_title_artist}")
        add(f"{title_artist} - {title_track}")

    add(f"{primary_artist} - {clean_title_no_artist}")
    add(f"{primary_artist} - {yt_title}")
    return queries

