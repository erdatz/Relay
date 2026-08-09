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
