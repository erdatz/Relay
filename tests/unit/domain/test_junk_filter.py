"""Tests for :mod:`spotify_to_tidal.domain.matching.junk_filter`."""

from spotify_to_tidal.domain.matching.junk_filter import (
    EXTENDED_JUNK_PATTERNS,
    JUNK_PATTERNS,
    contains_any_junk,
    is_junk_title,
)


def test_is_junk_title_detects_basic_patterns():
    assert is_junk_title("Song (karaoke version)")
    assert is_junk_title("Cool track 8d audio")
    assert is_junk_title("Hit nightcore remix")
    assert is_junk_title("Piano cover of foo")
    assert is_junk_title("Sad song reaction")


def test_is_junk_title_negative_examples():
    assert not is_junk_title("Normal song title")
    assert not is_junk_title("Original mix")
    assert not is_junk_title("")
    assert not is_junk_title(None)


def test_is_junk_title_case_insensitive():
    assert is_junk_title("Some KARAOKE version")
    assert is_junk_title("8D AUDIO version")


def test_extended_includes_basic():
    for p in JUNK_PATTERNS:
        assert p in EXTENDED_JUNK_PATTERNS


def test_extended_contains_cover_phrases():
    assert "originally performed by" in EXTENDED_JUNK_PATTERNS
    assert "karaoke version" in EXTENDED_JUNK_PATTERNS
    assert "in the style of" in EXTENDED_JUNK_PATTERNS


# ----------------------------------------------- contains_any_junk
def test_contains_any_junk_concatenates_inputs():
    # title is clean, artists contains "Piano Cover" — must be detected
    assert contains_any_junk("Normal Title", "Some Piano Cover Artist")
    assert not contains_any_junk("Normal Title", "Clean Artist")


def test_contains_any_junk_matches_legacy():
    # Same outcome as is_junk_title on the joined string
    for s in [
        "Song (karaoke)",
        "Karaoke Version Live",
        "Originally Performed By X",
        "Clean Track",
        "",
    ]:
        assert contains_any_junk(s) == is_junk_title(s, EXTENDED_JUNK_PATTERNS), s


def test_contains_any_junk_handles_none():
    assert not contains_any_junk(None)
    assert not contains_any_junk(None, None)
    assert not contains_any_junk(None, "")
    assert contains_any_junk(None, "Karaoke Mix")
