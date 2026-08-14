from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    MatchEvidence,
    PrecisionFirstPolicy,
    TrackIdentity,
    build_match_evidence,
)


def _evidence(title: float = 1.0, artist: float = 1.0, duration: float | None = 1.0):
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="candidate",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    return build_match_evidence(source, candidate)


def test_policy_score_is_public_and_uses_configured_weights():
    evidence = _evidence()

    default = PrecisionFirstPolicy()
    title_heavy = PrecisionFirstPolicy(
        title_weight=1.0, artist_weight=0.0, duration_weight=0.0
    )
    duration_heavy = PrecisionFirstPolicy(
        title_weight=0.0, artist_weight=0.0, duration_weight=1.0
    )

    assert default.score(evidence) == 1.0
    assert title_heavy.score(evidence) == 1.0
    assert duration_heavy.score(evidence) == 1.0


def test_policy_score_changes_with_weights_on_partial_evidence():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="candidate",
        title="Completely Different Title",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    evidence = build_match_evidence(source, candidate)

    default = PrecisionFirstPolicy().score(evidence)
    title_heavy = PrecisionFirstPolicy(
        title_weight=1.0, artist_weight=0.0, duration_weight=0.0
    ).score(evidence)
    artist_heavy = PrecisionFirstPolicy(
        title_weight=0.0, artist_weight=1.0, duration_weight=0.0
    ).score(evidence)

    assert title_heavy < artist_heavy
    assert default == round(
        0.45 * evidence.title_score
        + 0.35 * evidence.artist_score
        + 0.2 * evidence.duration_score,
        6,
    )


def test_policy_score_matches_legacy_scoring_for_default_weights():
    evidence = _evidence()
    from spotify_to_tidal.domain.matching.v2 import _score_evidence

    assert PrecisionFirstPolicy().score(evidence) == _score_evidence(evidence)
