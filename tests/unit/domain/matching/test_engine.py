from __future__ import annotations

import asyncio

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    InMemoryCatalogAdapter,
    SearchIntent,
    TrackIdentity,
    TrackMatchingEngine,
)


def test_find_match_accepts_strong_metadata_match():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="target",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    engine = TrackMatchingEngine(
        {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}
    )

    decision = asyncio.run(engine.find_match(source, "tidal"))

    assert (decision.status, decision.selected) == ("matched", candidate)


def test_find_match_returns_exact_for_equal_isrc():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Golden Hour",
        artists=("North Harbor",),
        isrc="ZZ-AAA-0000001",
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="exact",
        title="Golden Hour (Radio Edit)",
        artists=("North Harbor",),
        isrc="ZZAAA0000001",
    )
    adapter = InMemoryCatalogAdapter(
        "tidal",
        [candidate],
        capabilities=CatalogCapabilities(supports_isrc_search=True),
    )

    decision = asyncio.run(
        TrackMatchingEngine({"tidal": adapter}).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected, decision.evidence.isrc_match) == (
        "exact",
        candidate,
        True,
    )


def test_find_match_ranks_unicode_equivalent_metadata():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Canción del Corazón",
        artists=("María Sol",),
        duration_ms=187_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="accentless",
        title="Cancion del Corazon",
        artists=("Maria Sol",),
        duration_ms=188_000,
    )
    engine = TrackMatchingEngine(
        {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}
    )

    decision = asyncio.run(engine.find_match(source, "tidal"))

    assert decision.status == "matched"
    assert decision.alternatives[0].score == 0.993333


def test_find_match_distinguishes_catalog_unavailable_from_not_found():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Signal Fire",
        artists=("Mica Stone",),
    )
    adapter = InMemoryCatalogAdapter("tidal", [], unavailable=True)

    decision = asyncio.run(
        TrackMatchingEngine({"tidal": adapter}).find_match(source, "tidal")
    )

    assert decision.status == "unavailable"
    assert (decision.selected, decision.alternatives) == (None, ())


def test_find_match_exhausts_title_fallback_before_persisting_not_found():
    source = TrackIdentity(
        provider="spotify",
        native_id="source-fallback",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="target-fallback",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )

    class FallbackOnlyAdapter:
        provider = "tidal"
        capabilities = CatalogCapabilities()

        def __init__(self) -> None:
            self.intents: list[str] = []

        async def search(self, intent: SearchIntent):
            self.intents.append(intent.kind)
            return [candidate] if intent.kind == "title" else []

    adapter = FallbackOnlyAdapter()

    decision = asyncio.run(
        TrackMatchingEngine({"tidal": adapter}).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected) == ("matched", candidate)
    assert adapter.intents == ["title_artist", "title"]


def test_find_match_exposes_the_effective_policy_top1_and_margin():
    source = TrackIdentity(
        provider="spotify",
        native_id="source-policy-values",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=200_000,
        isrc="ZZAAA0000001",
    )
    contradictory = CatalogTrack(
        provider="tidal",
        native_id="contradictory",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=200_000,
        isrc="ZZBBB0000002",
    )
    accepted = CatalogTrack(
        provider="tidal",
        native_id="accepted",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=200_500,
    )

    decision = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [contradictory, accepted])}
        ).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected) == ("matched", accepted)
    assert (decision.top1_score, decision.margin) == (0.996667, 1.0)


def test_find_match_compares_separated_featured_artists_with_combined_catalog_artists():
    source = TrackIdentity(
        provider="ytmusic",
        native_id="source",
        title="Midnight Signal (feat. Nora Vale)",
        artists=("Atlas Bloom",),
        featured_artists=("Nora Vale",),
        duration_ms=214_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="featured",
        title="Midnight Signal",
        artists=("Atlas Bloom", "Nora Vale"),
        duration_ms=214_000,
    )

    decision = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}
        ).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected) == ("matched", candidate)


def test_find_match_deduplicates_catalog_ids_before_ranking():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Northern Lights",
        artists=("Paper Satellites",),
        duration_ms=232_000,
    )
    first = CatalogTrack(
        provider="tidal",
        native_id="same-id",
        title="Northern Lights",
        artists=("Paper Satellites",),
        duration_ms=232_000,
    )
    degraded_duplicate = CatalogTrack(
        provider="tidal",
        native_id="same-id",
        title="Unrelated",
        artists=("Unknown",),
        duration_ms=50_000,
    )

    decision = asyncio.run(
        TrackMatchingEngine(
            {
                "tidal": InMemoryCatalogAdapter(
                    "tidal", [first, degraded_duplicate]
                )
            }
        ).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected, len(decision.alternatives)) == (
        "matched",
        first,
        1,
    )


def test_find_match_treats_bracketed_version_as_metadata_not_core_title():
    source = TrackIdentity(
        provider="ytmusic",
        native_id="source",
        title="Signal Fire [Live]",
        artists=("Mica Stone",),
        duration_ms=245_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="live",
        title="Signal Fire",
        version="Live",
        artists=("Mica Stone",),
        duration_ms=246_000,
    )

    decision = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}
        ).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected) == ("matched", candidate)


def test_find_match_does_not_let_featured_artists_hide_primary_artist_conflict():
    featured = ("One", "Two", "Three", "Four", "Five", "Six")
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Shared Song",
        artists=("A",),
        featured_artists=featured,
        duration_ms=200_000,
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="wrong-primary",
        title="Shared Song",
        artists=("B",),
        featured_artists=featured,
        duration_ms=200_000,
    )

    decision = asyncio.run(
        TrackMatchingEngine(
            {"tidal": InMemoryCatalogAdapter("tidal", [candidate])}
        ).find_match(source, "tidal")
    )

    assert decision.status not in {"exact", "matched"}


def test_find_match_uses_exact_isrc_from_metadata_search_results():
    source = TrackIdentity(
        provider="spotify",
        native_id="source",
        title="Original Metadata",
        artists=("Original Artist",),
        isrc="ZZAAA0000099",
    )
    candidate = CatalogTrack(
        provider="tidal",
        native_id="exact-from-text-search",
        title="Localized Metadata",
        artists=("Localized Artist",),
        isrc="ZZAAA0000099",
    )
    adapter = InMemoryCatalogAdapter("tidal", [candidate])

    decision = asyncio.run(
        TrackMatchingEngine({"tidal": adapter}).find_match(source, "tidal")
    )

    assert (decision.status, decision.selected) == ("exact", candidate)
