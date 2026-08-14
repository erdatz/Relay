"""Provider-neutral observations for track-matching decisions."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from threading import Lock

from .v2 import MatchDecision, MatchStatus, Provider, TrackIdentity


@dataclass(frozen=True)
class MatchObservation:
    """One decision; ``sdk_calls`` excludes HTTP hidden inside provider SDKs."""

    source_provider: Provider
    source_id: str
    target_provider: Provider
    status: MatchStatus
    strategy: str | None
    matcher_version: str
    sdk_calls: int | None
    unique_candidates: int
    top1_score: float | None
    margin: float | None
    latency_ms: float
    stop_reason: str

    def as_dict(self) -> dict[str, object]:
        """Return a JSON-compatible copy of this observation."""
        return asdict(self)


@dataclass(frozen=True)
class MatchTelemetrySnapshot:
    observations: tuple[MatchObservation, ...]
    by_route: dict[str, int]
    by_status: dict[str, int]
    by_strategy: dict[str, int]

    def as_dict(self) -> dict[str, object]:
        """Return a detached JSON-compatible representation of the snapshot."""
        return {
            "observations": [observation.as_dict() for observation in self.observations],
            "by_route": dict(self.by_route),
            "by_status": dict(self.by_status),
            "by_strategy": dict(self.by_strategy),
        }


class MatchTelemetryCollector:
    """Collect observations without depending on provider SDK objects."""

    def __init__(self) -> None:
        self._observations: list[MatchObservation] = []
        self._lock = Lock()

    def record(
        self,
        *,
        source_track: TrackIdentity,
        target_provider: Provider,
        decision: MatchDecision,
        unique_candidates: int,
        latency_ms: float,
        stop_reason: str,
        sdk_calls: int | None = None,
    ) -> int:
        """Record one decision and return its collector-local observation id."""
        if unique_candidates < 0:
            raise ValueError("unique_candidates must be non-negative")
        if latency_ms < 0:
            raise ValueError("latency_ms must be non-negative")
        if sdk_calls is not None and sdk_calls < 0:
            raise ValueError("sdk_calls must be non-negative")
        observation = MatchObservation(
            source_provider=source_track.provider,
            source_id=source_track.native_id,
            target_provider=target_provider,
            status=decision.status,
            strategy=decision.strategy,
            matcher_version=decision.matcher_version,
            sdk_calls=sdk_calls,
            unique_candidates=unique_candidates,
            top1_score=decision.top1_score,
            margin=decision.margin,
            latency_ms=latency_ms,
            stop_reason=stop_reason,
        )
        with self._lock:
            self._observations.append(observation)
            return len(self._observations) - 1

    def update_sdk_calls(self, observation_id: int, *, sdk_calls: int) -> None:
        """Replace the provisional count with adapter-visible SDK invocations."""
        if sdk_calls < 0:
            raise ValueError("sdk_calls must be non-negative")
        with self._lock:
            self._observations[observation_id] = replace(
                self._observations[observation_id], sdk_calls=sdk_calls
            )

    def snapshot(self) -> MatchTelemetrySnapshot:
        """Return stable observations and aggregate counts at this instant."""
        with self._lock:
            observations = tuple(self._observations)
        by_route: dict[str, int] = {}
        by_status: dict[str, int] = {}
        by_strategy: dict[str, int] = {}
        for observation in observations:
            route = f"{observation.source_provider}->{observation.target_provider}"
            strategy = observation.strategy or "none"
            by_route[route] = by_route.get(route, 0) + 1
            by_status[observation.status] = by_status.get(observation.status, 0) + 1
            by_strategy[strategy] = by_strategy.get(strategy, 0) + 1
        return MatchTelemetrySnapshot(observations, by_route, by_status, by_strategy)


__all__ = [
    "MatchObservation",
    "MatchTelemetryCollector",
    "MatchTelemetrySnapshot",
]
