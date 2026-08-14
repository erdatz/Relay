from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    TrackIdentity,
    build_match_evidence,
)


def test_evidence_records_strong_contradictions_without_hiding_signal_quality():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Mirror Lake",
        artists=("Static Gardens",),
        duration_ms=211_000,
        isrc="zzaaa-0000017",
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="candidate",
        title="Mirror Lake",
        artists=("Static Gardens",),
        duration_ms=211_000,
        isrc="ZZBBB0000017",
    )

    evidence = build_match_evidence(source, candidate)

    assert evidence.isrc_match is False
    assert evidence.contradictions == ("isrc",)
    assert (evidence.title_score, evidence.artist_score) == (1.0, 1.0)
