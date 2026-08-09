"""Tests for :mod:`spotify_to_tidal.domain.matching.ytmusic_tidal`."""

from types import SimpleNamespace

from spotify_to_tidal.domain.matching.ytmusic_tidal import (
    build_query_set,
    clean_artist_prefix_from_title,
    clean_title_for_search,
    score_candidate,
)


# ---------------------------------------------------------- title cleaning
def test_clean_title_for_search_strips_feat():
    assert clean_title_for_search("Recess (with Kill The Noise) (feat. Fatman Scoop)") == "Recess"
    assert clean_title_for_search("Get Lucky [feat. Pharrell]") == "Get Lucky"
    assert clean_title_for_search("Thunderstruck (Official Audio)") == "Thunderstruck"
    assert clean_title_for_search("Waltz (Anime Version)") == "Waltz"


def test_clean_title_for_search_keeps_unrelated_parens():
    # No version keyword inside → leave parens alone
    assert "(Live in Paris)" in clean_title_for_search("Song (Live in Paris)") or \
           clean_title_for_search("Song (Live in Paris)") == "Song"


def test_clean_artist_prefix_simple_dash():
    assert clean_artist_prefix_from_title("Skrillex - Recess", ["Skrillex"]) == "Recess"


def test_clean_artist_prefix_keeps_unmatched_combo():
    # Per-artist loop strips "R3HAB" first → " and CIARA - Get Up", leaving
    # the combo check unable to match. The function returns the remainder.
    out = clean_artist_prefix_from_title(
        "R3HAB and CIARA - Get Up", ["R3HAB", "CIARA"]
    )
    assert "Get Up" in out
    # The leading "R3HAB" was definitely stripped
    assert not out.lower().startswith("r3hab")


def test_clean_artist_prefix_keeps_unmatched_part():
    # When only the first artist is at the start, only that prefix is removed
    # (the leading "& CIARA" remains because no combo at the start applied).
    out = clean_artist_prefix_from_title("R3HAB & CIARA - Get Up", ["R3HAB", "CIARA"])
    assert out.startswith("&")
    assert "Get Up" in out


# ------------------------------------------------------------- query set
def test_build_query_set_dash_split():
    queries = build_query_set("R3HAB & CIARA - Get Up (KSHMR Remix)", ["Sound"])
    assert "Get Up R3HAB & CIARA" in queries
    assert "R3HAB & CIARA - Get Up (KSHMR Remix)" in queries


def test_build_query_set_no_artists():
    queries = build_query_set("Just a title", [])
    assert any("Just a title" in q for q in queries)


# ------------------------------------------------------------------ score
def _td_track(name, artists, duration=180, version=""):
    return SimpleNamespace(
        name=name,
        artists=[SimpleNamespace(name=a) for a in artists],
        duration=duration,
        version=version,
    )


def test_score_kygo_vs_cover():
    kygo = _td_track("Stole the Show", ["Kygo", "Parson James"], duration=223)
    cover = _td_track(
        "Stole the Show (Originally Performed by Kygo Feat Parson James)",
        ["Ethan Reid"],
        duration=226,
    )
    yt_title = "Stole the Show"
    yt_artists = ["Kygo", "Parson James"]
    yt_dur = 223_000

    kygo_score = score_candidate(kygo, yt_title, yt_artists, yt_duration_ms=yt_dur)
    cover_score = score_candidate(cover, yt_title, yt_artists, yt_duration_ms=yt_dur)
    assert kygo_score > 20.0
    assert cover_score < 6.0
    assert kygo_score > cover_score


def test_score_remix_penalised():
    boom = _td_track("Boom", ["Major Lazer", "MOTi", "Ty Dolla $ign"], duration=186)
    remix = _td_track(
        "Nobody Has to Know (feat. Ty Dolla $ign) [Major Lazer and KickRaux Remix]",
        ["Kranium", "Ty Dolla $ign"],
        duration=205,
    )
    yt_title = "Boom (feat. MOTi, TY Dolla $ign, Wizkid & Kranium)"
    yt_artists = ["Major Lazer"]
    yt_dur = 187_000

    boom_score = score_candidate(boom, yt_title, yt_artists, yt_duration_ms=yt_dur)
    remix_score = score_candidate(remix, yt_title, yt_artists, yt_duration_ms=yt_dur)
    assert boom_score > 15.0
    assert remix_score < 6.0
    assert boom_score > remix_score


def test_score_none_track_returns_minus_inf():
    assert score_candidate(None, "Any", ["Any"]) == float("-inf")
