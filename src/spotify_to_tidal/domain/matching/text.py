"""Text normalisation helpers shared across all matching algorithms.

Every function in this module is **pure** and **idempotent**, so the
expensive ones are wrapped in :func:`functools.lru_cache`. This is the
single biggest win in the matching pipeline because
:func:`canonicalize_text`/:func:`norm_tokens` are called millions of
times against a small set of distinct strings (the same Spotify or
YouTube track is compared against dozens of Tidal candidates, then
again from a fallback query, then again from the album-search path).

The caches are size-bounded (``maxsize=8192``) so memory stays flat
even on huge playlists.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

__all__ = [
    "normalize",
    "canonicalize_text",
    "compact_text",
    "fuzzy_ratio",
    "simple",
    "norm_tokens",
]


# ---------------------------------------------------------------------------
# Pre-compiled regex (compiling is ~10× slower than matching)
# ---------------------------------------------------------------------------
_NON_WORD = re.compile(r"[^\w\s]")
_WHITESPACE = re.compile(r"\s+")

_CANON_REPLACEMENTS = (
    ("&", " and "),
    (" feat. ", " "),
    (" feat ", " "),
    (" featuring ", " "),
    (" ft. ", " "),
    (" ft ", " "),
    (" x ", " "),
    ("$", "s"),
)


@lru_cache(maxsize=8192)
def normalize(s: str) -> str:
    """ASCII-fold a string (NFD + strip combining marks).

    Also maps ``ß`` → ``ss`` so German titles (e.g. ``Straße`` vs
    ``Strasse``) collide on canonicalisation.
    """
    s = s.replace("ß", "ss")
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode("ascii")


@lru_cache(maxsize=8192)
def canonicalize_text(input_string: str | None) -> str:
    """Lower-case, ASCII-fold and squash common artist annotations.

    Replaces ``feat./ft./featuring`` with a space, ``&`` with ``and``,
    ``$`` with ``s``, then collapses non-alphanumeric characters to
    spaces and trims duplicate whitespace.
    """
    if not input_string:
        return ""
    text = normalize(input_string).lower()
    text = unicodedata.normalize("NFKC", text)
    for old, new in _CANON_REPLACEMENTS:
        text = text.replace(old, new)
    # Single str.translate would be faster but we need to keep behaviour
    # identical to the legacy implementation (which collapses runs of
    # punctuation into spaces and then collapses spaces).
    cleaned_chars = [
        ch if (ch.isalnum() or ch.isspace()) else " " for ch in text
    ]
    return _WHITESPACE.sub(" ", "".join(cleaned_chars)).strip()


@lru_cache(maxsize=8192)
def compact_text(input_string: str | None) -> str:
    """Like :func:`canonicalize_text` but without spaces."""
    return canonicalize_text(input_string).replace(" ", "")


@lru_cache(maxsize=8192)
def fuzzy_ratio(a: str | None, b: str | None) -> float:
    """Difflib ratio over :func:`canonicalize_text`-ed inputs.

    ``SequenceMatcher`` is O(N×M); caching the result for repeated
    ``(a, b)`` pairs (which happens constantly because the same Spotify
    track is compared against every Tidal candidate) is essentially free
    memory for a meaningful CPU saving.
    """
    return SequenceMatcher(None, canonicalize_text(a), canonicalize_text(b)).ratio()


@lru_cache(maxsize=8192)
def simple(input_string: str | None) -> str:
    """Take the first part of a string before any ``-``/``(``/``[`` separator.

    Useful to strip subtitle/version annotations that change between
    Spotify and Tidal (``- Remastered 2009`` vs ``(Remastered)``).
    """
    if not input_string:
        return ""
    return (
        input_string.split("-", 1)[0]
        .strip()
        .split("(", 1)[0]
        .strip()
        .split("[", 1)[0]
        .strip()
    )


@lru_cache(maxsize=8192)
def _norm_tokens_tuple(text: str) -> tuple[str, ...]:
    """Cached, immutable backing for :func:`norm_tokens` (lists aren't hashable)."""
    if not text:
        return ()
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = s.lower()
    s = _NON_WORD.sub(" ", s)
    return tuple(
        t for t in s.split() if len(t) > 1 or (len(t) == 1 and not t.isascii())
    )


def norm_tokens(text: str) -> list[str]:
    """Lower-case + NFKD-fold + tokenise on whitespace.

    Keeps non-ASCII single-character tokens (used by the YT Music
    matcher to preserve CJK names like ``スネオヘアー``) while
    discarding single ASCII letters which are usually noise.

    The hot work is delegated to a cached, hashable tuple-returning
    helper so repeated calls with the same input are O(1).
    """
    if not text:
        return []
    return list(_norm_tokens_tuple(text))
