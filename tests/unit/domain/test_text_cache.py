"""Tests for the text-normalisation caches.

These don't try to measure wall-clock time (flaky on CI) — they verify
*that* caching happens by inspecting :meth:`cache_info` on each
``lru_cache``-wrapped function.
"""

from spotify_to_tidal.domain.matching.text import (
    _norm_tokens_tuple,
    canonicalize_text,
    compact_text,
    fuzzy_ratio,
    norm_tokens,
    normalize,
    simple,
)


def _reset_caches():
    """Clear every text cache so each test starts from a clean slate."""
    for fn in (
        normalize, canonicalize_text, compact_text, fuzzy_ratio, simple,
        _norm_tokens_tuple,
    ):
        fn.cache_clear()


def test_canonicalize_text_is_cached():
    _reset_caches()
    canonicalize_text("Hello World")
    canonicalize_text("Hello World")
    canonicalize_text("Hello World")
    info = canonicalize_text.cache_info()
    assert info.hits >= 2
    assert info.misses == 1


def test_compact_text_is_cached():
    _reset_caches()
    compact_text("Hello World")
    compact_text("Hello World")
    info = compact_text.cache_info()
    assert info.hits >= 1


def test_fuzzy_ratio_is_cached_for_same_pair():
    _reset_caches()
    fuzzy_ratio("a", "b")
    fuzzy_ratio("a", "b")
    fuzzy_ratio("a", "b")
    info = fuzzy_ratio.cache_info()
    assert info.hits >= 2


def test_norm_tokens_returns_list_but_shares_tuple_cache():
    _reset_caches()
    out1 = norm_tokens("Hello World")
    out2 = norm_tokens("Hello World")
    assert isinstance(out1, list)
    assert out1 == out2 == ["hello", "world"]
    info = _norm_tokens_tuple.cache_info()
    assert info.hits >= 1


def test_simple_is_cached():
    _reset_caches()
    simple("Track - Remastered")
    simple("Track - Remastered")
    info = simple.cache_info()
    assert info.hits >= 1
