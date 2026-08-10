"""Tests for :mod:`spotify_to_tidal.domain.matching.spotify_tidal`.

These are pure unit tests — no Spotify or Tidal client needed. The
"Tidal track" is a plain duck-typed object.
"""

from types import SimpleNamespace

from spotify_to_tidal.domain.matching.spotify_tidal import (
    _split_artist_name,
    artist_match,
    duration_match,
    is_high_confidence_match,
    is_similar_album,
    isrc_match,
    match,
    match_confidence,
    name_match,
)


def _tidal_track(
    name="Song",
    artists=("Artist",),
    duration=180,
    isrc="ABCDE1234567",
    version="",
):
    return SimpleNamespace(
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        duration=duration,
        isrc=isrc,
        version=version,
    )


def _spotify_track(
    name="Song",
    artists=("Artist",),
    duration_ms=180_000,
    isrc="ABCDE1234567",
    track_id="sp123",
):
    return {
        "id": track_id,
        "name": name,
        "artists": [{"name": a} for a in artists],
        "external_ids": {"isrc": isrc} if isrc else {},
        "duration_ms": duration_ms,
    }


# ---------------------------------------------------------------- atomic
def test_isrc_match_positive():
    assert isrc_match(_tidal_track(), _spotify_track())


def test_isrc_match_mismatch():
    assert not isrc_match(_tidal_track(isrc="OTHER"), _spotify_track())


def test_isrc_match_case_insensitive():
    """ISRC is case-insensitive per spec; real casing differs across platforms."""
    assert isrc_match(_tidal_track(isrc="abcde1234567"), _spotify_track(isrc="ABCDE1234567"))


def test_isrc_match_none_tidal_is_mismatch():
    assert not isrc_match(_tidal_track(isrc=None), _spotify_track())


def test_isrc_match_missing_in_spotify():
    sp = _spotify_track(isrc=None)
    assert not isrc_match(_tidal_track(), sp)


def test_duration_match_within_tolerance():
    assert duration_match(_tidal_track(duration=181), _spotify_track(duration_ms=180_000))


def test_duration_match_out_of_tolerance():
    assert not duration_match(_tidal_track(duration=200), _spotify_track(duration_ms=180_000))


def test_name_match_substring():
    # Same titles → match
    assert name_match(_tidal_track(name="My Song"), _spotify_track(name="My Song"))


def test_name_match_remix_mismatch():
    # Tidal says remix, Spotify doesn't → MUST NOT match (exclusion rule)
    assert not name_match(
        _tidal_track(name="My Song (Remix)"), _spotify_track(name="My Song")
    )


def test_name_match_live_mismatch():
    assert not name_match(_tidal_track(name="My Song (Live)"), _spotify_track(name="My Song"))


def test_name_match_acoustic_mismatch():
    assert not name_match(_tidal_track(name="My Song (Acoustic)"), _spotify_track(name="My Song"))


def test_name_match_edit_mismatch():
    assert not name_match(_tidal_track(name="My Song (Radio Edit)"), _spotify_track(name="My Song"))


def test_name_match_version_mismatch():
    assert not name_match(_tidal_track(name="My Song (Album Version)"), _spotify_track(name="My Song"))


def test_name_match_live_inside_word_still_matches():
    # "live" as substring inside "alive" on BOTH sides does not trigger the exclusion
    assert name_match(_tidal_track(name="Alive"), _spotify_track(name="Alive"))


def test_name_match_instrumental_mismatch():
    td = _tidal_track(name="Song (Instrumental)")
    sp = _spotify_track(name="Song")
    assert not name_match(td, sp)


def test_artist_match_intersection():
    td = _tidal_track(artists=("A", "B"))
    sp = _spotify_track(artists=("B", "C"))
    assert artist_match(td, sp)


def test_artist_match_disjoint_close_fuzzy():
    td = _tidal_track(artists=("Artiste",))
    sp = _spotify_track(artists=("Artist",))
    assert artist_match(td, sp)


# ----------------------------------------------------------- confidence
def test_match_confidence_isrc_returns_one():
    score, details = match_confidence(_tidal_track(), _spotify_track())
    assert score == 1.0
    assert details["isrc_ok"] is True


def test_match_confidence_no_isrc_drops_below_one():
    # Different durations so the duration bonus doesn't help, and no ISRC
    sp = _spotify_track(name="My Song", artists=("Artist",), duration_ms=120_000, isrc=None)
    td = _tidal_track(name="Totally Different Title", artists=("Other",), duration=240)
    score, details = match_confidence(td, sp)
    assert score < 1.0
    assert details["isrc_ok"] is False


def test_is_high_confidence_match_isrc_always_true():
    assert is_high_confidence_match(_tidal_track(), _spotify_track()) is True


def test_high_confidence_strict_name_artist_duration():
    """Branch 2: without ISRC, strict name + artist + duration → True."""
    sp = _spotify_track(name="My Song", artists=("Artist",), duration_ms=180_000, isrc=None)
    td = _tidal_track(name="My Song", artists=("Artist",), duration=180, isrc=None)
    assert is_high_confidence_match(td, sp) is True


def test_high_confidence_rejects_live_version_with_same_artist_duration():
    """"Song (Live)" must NOT match "Song" even when artist and duration agree."""
    sp = _spotify_track(name="My Song", artists=("Artist",), duration_ms=180_000, isrc=None)
    td = _tidal_track(name="My Song (Live)", artists=("Artist",), duration=180, isrc=None)
    assert is_high_confidence_match(td, sp) is False


def test_high_confidence_rejects_wrong_artist():
    """Identical name but different artist → not high confidence."""
    sp = _spotify_track(name="My Song", artists=("Artist",), duration_ms=180_000, isrc=None)
    td = _tidal_track(name="My Song", artists=("Someone Else",), duration=180, isrc=None)
    assert is_high_confidence_match(td, sp) is False


def test_high_confidence_rejects_wrong_duration():
    """Identical name and artist but very different duration → not high confidence."""
    sp = _spotify_track(name="My Song", artists=("Artist",), duration_ms=180_000, isrc=None)
    td = _tidal_track(name="My Song", artists=("Artist",), duration=300, isrc=None)
    assert is_high_confidence_match(td, sp) is False


def test_duration_match_none_is_mismatch_not_crash():
    td = _tidal_track(duration=None)
    assert duration_match(td, _spotify_track()) is False


def test_match_confidence_duration_none_no_crash():
    td = _tidal_track(duration=None, isrc=None)
    score, details = match_confidence(td, _spotify_track(isrc=None))
    assert details["duration_score"] == 0.0
    assert score < 1.0


def test_match_requires_track_id():
    sp = _spotify_track(track_id="")
    assert match(_tidal_track(), sp) is False


# --------------------------------------------------------------- album
def test_is_similar_album_positive():
    td_album = SimpleNamespace(
        name="My Album", artists=[SimpleNamespace(name="Artist")]
    )
    sp_album = {"name": "My Album", "artists": [{"name": "Artist"}]}
    assert is_similar_album(sp_album, td_album)


def test_is_similar_album_different_artist():
    td_album = SimpleNamespace(
        name="My Album", artists=[SimpleNamespace(name="Other")]
    )
    sp_album = {"name": "My Album", "artists": [{"name": "Artist"}]}
    assert not is_similar_album(sp_album, td_album)


# ------------------------------------------------------- _split_artist_name
def test_split_artist_name_and():
    assert _split_artist_name("Simon and Garfunkel") == ["simon", "garfunkel"]


def test_split_artist_name_ampersand():
    # `&` is canonicalised to `and` first, so the function returns the
    # already-canonicalised split (lower-cased + dollar sign → s).
    assert _split_artist_name("Ty Dolla $ign & Kanye West") == [
        "ty dolla sign",
        "kanye west",
    ]


def test_split_artist_name_comma():
    # `,` is canonicalised away (non-alnum) and `&` is canonicalised to
    # ` and ` — both land in the "and" branch.
    assert _split_artist_name("Earth, Wind & Fire") == ["earth wind", "fire"]


def test_split_artist_name_x():
    assert _split_artist_name("R3HAB x CIARA") == ["R3HAB", "CIARA"]


def test_split_artist_name_no_separator():
    assert _split_artist_name("Single Artist") == ["Single Artist"]


def test_split_artist_name_case_insensitive_ampersand():
    # Capital "And" must still split
    assert _split_artist_name("Hall And Oates") == ["hall", "oates"]


def test_name_match_alive_vs_live_version_rejected():
    """"Alive" vs "Alive (Live)": the live token appears on one side only
    (word-boundary matching), so the exclusion fires."""
    assert not name_match(
        _tidal_track(name="Alive (Live)"), _spotify_track(name="Alive")
    )


def test_name_match_deluxe_edition_still_matches():
    """"Deluxe Edition" must NOT trip the "edit" exclusion (substring trap)."""
    assert name_match(
        _tidal_track(name="My Song (Deluxe Edition)"), _spotify_track(name="My Song")
    )
