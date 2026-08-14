"""Tests for Phase 5 matcher activation (feature flag per route)."""

from __future__ import annotations

import asyncio

import pytest

from spotify_to_tidal.domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    TrackIdentity,
    TrackMatchingEngine,
)
from spotify_to_tidal.services.matcher_activation import (
    V2MatchAuthority,
    build_destination_matcher,
)
from spotify_to_tidal.services.shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)


def _fake_spotify_session():
    class _FakeSpotify:
        def search(self, *args, **kwargs):
            return {"tracks": {"items": [], "next": None}}

    return _FakeSpotify()


def test_legacy_mode_builds_nothing():
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode="legacy",
        target_session=_fake_spotify_session(),
    )
    assert matcher is None


def test_shadow_mode_builds_shadow_runner_with_real_adapter():
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode="shadow",
        target_session=_fake_spotify_session(),
    )
    assert isinstance(matcher, ShadowMatchRunner)


def test_shadow_mode_works_for_ytmusic_destination_route():
    class _FakeYTMusic:
        def search(self, *args, **kwargs):
            return []

    matcher = build_destination_matcher(
        route="tidal_to_ytmusic",
        mode="shadow",
        target_session=_FakeYTMusic(),
    )
    assert isinstance(matcher, ShadowMatchRunner)


def test_v2_mode_builds_authority_with_real_adapter():
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode="v2",
        target_session=_fake_spotify_session(),
    )
    assert isinstance(matcher, V2MatchAuthority)


def test_v2_mode_supported_on_every_cross_provider_route():
    fake_sessions = {
        "spotify": _fake_spotify_session(),
        "ytmusic": type("YT", (), {"search": lambda *a, **k: []})(),
        "tidal": type(
            "Tidal",
            (),
            {
                "get_tracks_by_isrc": lambda *a, **k: [],
                "search": lambda *a, **k: [],
            },
        )(),
    }
    for route in (
        "tidal_to_spotify",
        "ytmusic_to_spotify",
        "tidal_to_ytmusic",
        "spotify_to_ytmusic",
        "spotify_to_tidal",
        "ytmusic_to_tidal",
    ):
        matcher = build_destination_matcher(
            route=route,
            mode="v2",
            target_session=fake_sessions[route.split("_to_", 1)[1]],
        )
        assert isinstance(matcher, V2MatchAuthority), route


def test_authority_decides_through_the_engine():
    candidate = CatalogTrack(
        provider="spotify",
        native_id="sp1",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )
    engine = TrackMatchingEngine(
        {
            "spotify": _InMemoryAdapter(
                "spotify",
                [candidate],
                capabilities=CatalogCapabilities(supports_isrc_search=True),
            )
        }
    )
    authority = V2MatchAuthority(engine)
    source = TrackIdentity(
        provider="tidal",
        native_id="t1",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )

    decision = asyncio.run(authority.decide(source, "spotify"))

    assert decision.status == "matched"
    assert decision.selected == candidate


def test_v2_authority_can_attach_cache_and_telemetry(tmp_path):
    from spotify_to_tidal.domain.matching.telemetry import MatchTelemetryCollector
    from spotify_to_tidal.infrastructure.matching_cache_v2 import MatchCacheV2

    cache = MatchCacheV2(tmp_path / "v2.db")
    telemetry = MatchTelemetryCollector()
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode="v2",
        target_session=_fake_spotify_session(),
        cache=cache,
        telemetry=telemetry,
    )
    assert isinstance(matcher, V2MatchAuthority)
    assert matcher.engine is not None
    cache.close()


def test_unknown_route_with_v2_raises():
    with pytest.raises(ValueError):
        build_destination_matcher(
            route="tidal_to_mars",
            mode="v2",
            target_session=_fake_spotify_session(),
        )


def test_shadow_runner_collects_comparisons_with_real_adapter():
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode="shadow",
        target_session=_fake_spotify_session(),
    )
    collector = matcher.collector
    source = TrackIdentity(
        provider="tidal",
        native_id="t1",
        title="Golden Hour",
        artists=("North Harbor",),
        duration_ms=201_000,
    )

    comparison = asyncio.run(
        matcher.observe(
            source_track=source,
            target_provider="spotify",
            legacy_target_id=None,
        )
    )

    assert comparison is not None
    assert collector.snapshot().comparisons[0].source_id == "t1"


def test_rollback_is_immediate_by_configuration_only():
    """Flipping the flag back to legacy rebuilds a None runner: rollback is
    a config edit, not a deployment."""
    from spotify_to_tidal.config import AppConfig

    cfg = AppConfig({"matching": {"routes": {"tidal_to_spotify": "v2"}}})
    assert cfg.matching_mode("tidal_to_spotify") == "v2"
    cfg = AppConfig({"matching": {"routes": {"tidal_to_spotify": "legacy"}}})
    assert cfg.matching_mode("tidal_to_spotify") == "legacy"
    matcher = build_destination_matcher(
        route="tidal_to_spotify",
        mode=cfg.matching_mode("tidal_to_spotify"),
        target_session=_fake_spotify_session(),
    )
    assert matcher is None


def test_open_matcher_for_route_resolves_mode_and_closes_cache(tmp_path):
    from spotify_to_tidal.config import AppConfig
    from spotify_to_tidal.services.matcher_activation import (
        open_matcher_for_route,
    )

    legacy = AppConfig({})
    shadow_runner, authority, cache = open_matcher_for_route(
        legacy, "tidal_to_spotify", _fake_spotify_session()
    )
    assert (shadow_runner, authority, cache) == (None, None, None)

    v2_cfg = AppConfig({"matching": {"routes": {"tidal_to_spotify": "v2"}}})
    shadow_runner, authority, cache = open_matcher_for_route(
        v2_cfg, "tidal_to_spotify", _fake_spotify_session()
    )
    assert shadow_runner is None
    assert isinstance(authority, V2MatchAuthority)
    assert cache is not None
    cache.close()


class _InMemoryAdapter:
    provider = "spotify"

    def __init__(self, provider, tracks, *, capabilities=None):
        self.provider = provider
        self._tracks = tuple(tracks)
        self.capabilities = capabilities or CatalogCapabilities()

    async def search(self, intent):
        return self._tracks
