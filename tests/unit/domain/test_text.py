"""Tests for :mod:`spotify_to_tidal.domain.matching.text`."""

from spotify_to_tidal.domain.matching.text import (
    canonicalize_text,
    compact_text,
    fuzzy_ratio,
    norm_tokens,
    normalize,
    simple,
)


def test_normalize_strips_accents():
    assert normalize("Café") == "Cafe"
    assert normalize("Naïve") == "Naive"
    assert normalize("Über") == "Uber"


def test_normalize_maps_eszett_to_ss():
    # "ß" is not in the ASCII set; NFD + ignore would drop it. The
    # explicit "ss" mapping makes German titles collide with their
    # ASCII counterparts.
    assert normalize("Straße") == "Strasse"


def test_canonicalize_text_replaces_annotations():
    assert canonicalize_text("Track feat. Someone") == "track someone"
    assert canonicalize_text("Track ft. Someone") == "track someone"
    assert canonicalize_text("A & B") == "a and b"
    assert canonicalize_text("A$AP Rocky") == "asap rocky"


def test_canonicalize_text_empty():
    assert canonicalize_text(None) == ""
    assert canonicalize_text("") == ""


def test_compact_text_strips_spaces():
    assert compact_text("hello world") == "helloworld"
    assert compact_text("A & B") == "aandb"


def test_simple_strips_subtitles():
    assert simple("Track - Remastered") == "Track"
    assert simple("Track (feat.)") == "Track"
    assert simple("Track [edit]") == "Track"
    assert simple(None) == ""


def test_fuzzy_ratio_basic():
    assert fuzzy_ratio("hello", "hello") == 1.0
    assert 0.0 <= fuzzy_ratio("hello", "world") <= 1.0


def test_norm_tokens_keeps_cjk():
    # Japanese characters must NOT be stripped
    assert norm_tokens("スネオヘアー") == ["スネオヘアー"]
    assert norm_tokens("Waltz (スネオヘアー)") == ["waltz", "スネオヘアー"]


def test_norm_tokens_lowercases():
    assert norm_tokens("Hello World") == ["hello", "world"]


def test_norm_tokens_empty():
    assert norm_tokens("") == []
    assert norm_tokens(None) == []
