"""Per-route matcher activation for the Phase 5 rollout.

Builds the runner that a destination sync service should use for a route
according to its configured mode:

- ``legacy``: no runner; the legacy matcher stays authoritative;
- ``shadow``: a :class:`ShadowMatchRunner` observes v2 decisions while the
  legacy matcher keeps writing (comparisons are collected, never applied);
- ``v2``: a :class:`V2MatchAuthority` makes the decision itself and its
  selected target id becomes the id written to the destination.

The factory only wires the destination provider adapter and the v2 cache /
telemetry; the services keep their existing injection seams.
"""

from __future__ import annotations

from typing import Protocol

from ..domain.matching.v2 import (
    MatchDecision,
    Provider,
    TrackIdentity,
    TrackMatchingEngine,
)
from .shadow_matching import (
    ShadowComparisonCollector,
    ShadowMatchRunner,
)

__all__ = [
    "V2MatchAuthority",
    "build_destination_matcher",
    "open_matcher_for_route",
]

DEFAULT_V2_CACHE_PATH = ".match-cache-v2.db"

# All six cross-provider routes can run v2: every destination provider
# has a wired catalog adapter.
V2_SUPPORTED_ROUTES = frozenset(
    {
        "tidal_to_spotify",
        "ytmusic_to_spotify",
        "tidal_to_ytmusic",
        "spotify_to_ytmusic",
        "spotify_to_tidal",
        "ytmusic_to_tidal",
    }
)


class MatchAuthority(Protocol):
    """Authoritative v2 matcher: the decision replaces the legacy outcome."""

    async def decide(
        self, source_track: TrackIdentity, target_provider: Provider
    ) -> MatchDecision: ...


class V2MatchAuthority:
    """Runs the v2 engine and its decision is the one applied downstream.

    Unlike :class:`ShadowMatchRunner`, nothing here is observational: the
    returned decision is authoritative. Cache and telemetry are wired into
    the engine so decisions persist and can be calibrated later.
    """

    def __init__(self, engine: TrackMatchingEngine) -> None:
        self._engine = engine

    @property
    def engine(self) -> TrackMatchingEngine:
        return self._engine

    async def decide(
        self, source_track: TrackIdentity, target_provider: Provider
    ) -> MatchDecision:
        return await self._engine.find_match(source_track, target_provider)


def build_destination_matcher(
    *,
    route: str,
    mode: str,
    target_session: object,
    cache: object | None = None,
    telemetry: object | None = None,
) -> V2MatchAuthority | ShadowMatchRunner | None:
    """Build the runner for ``route`` according to its configured ``mode``.

    ``target_session`` is the SDK session of the *destination* provider
    (the one v2 searches), so the wired adapter matches the service that
    consumes the runner. ``cache`` is a ``MatchCacheV2`` and ``telemetry``
    a ``MatchTelemetryCollector``; both optional.
    """
    if mode == "legacy":
        return None

    if mode not in {"shadow", "v2"}:
        raise ValueError(f"unsupported matcher mode: {mode!r}")

    destination_provider = route.split("_to_", 1)[1]
    if mode == "v2" and route not in V2_SUPPORTED_ROUTES:
        raise ValueError(
            f"v2 mode is not supported yet for route {route!r}; "
            "activate v2 only on routes whose destination adapter is wired"
        )

    from ..domain.matching.v2 import CatalogAdapter

    adapter = _build_adapter(destination_provider, target_session)
    engine = TrackMatchingEngine(
        {destination_provider: adapter},  # type: ignore[dict-item]
        cache=cache,  # type: ignore[arg-type]
        telemetry=telemetry,  # type: ignore[arg-type]
    )
    if mode == "shadow":
        return ShadowMatchRunner(engine, ShadowComparisonCollector())
    return V2MatchAuthority(engine)


def _build_adapter(provider: str, session: object):
    if provider == "spotify":
        from ..providers.spotify.catalog import SpotifyCatalogAdapter

        return SpotifyCatalogAdapter(session)
    if provider == "tidal":
        from ..providers.tidal.catalog import TidalCatalogAdapter

        return TidalCatalogAdapter(session)
    if provider == "ytmusic":
        from ..providers.ytmusic.catalog import YTMusicCatalogAdapter

        return YTMusicCatalogAdapter(session)
    raise ValueError(f"unknown destination provider: {provider!r}")


def open_matcher_for_route(
    config: object,
    route: str,
    target_session: object,
) -> tuple[object | None, object | None, object | None]:
    """Resolve the configured mode and open the runner + v2 cache for a route.

    Convenience used by the CLI commands: returns
    ``(shadow_runner, authority, v2_cache)`` where ``v2_cache`` is a
    :class:`MatchCacheV2` opened only when the mode is ``shadow`` or ``v2``
    (the caller must close it). In ``legacy`` mode all three are ``None``.
    """
    mode = getattr(config, "matching_mode", None)
    mode = mode(route) if callable(mode) else "legacy"
    cache = None
    if mode in {"shadow", "v2"}:
        from ..infrastructure.matching_cache_v2 import MatchCacheV2

        cache = MatchCacheV2(DEFAULT_V2_CACHE_PATH)
    matcher = build_destination_matcher(
        route=route,
        mode=mode,
        target_session=target_session,
        cache=cache,
    )
    shadow_runner = matcher if isinstance(matcher, ShadowMatchRunner) else None
    authority = matcher if isinstance(matcher, V2MatchAuthority) else None
    return shadow_runner, authority, cache
