"""Provider-neutral, precision-first track matching."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from threading import Lock
from time import perf_counter
from typing import TYPE_CHECKING, Any, Literal, Protocol, Sequence, cast

if TYPE_CHECKING:
    from .telemetry import MatchTelemetryCollector
    from ...infrastructure.matching_cache_v2 import MatchCacheV2, MatchKey


Provider = Literal["spotify", "tidal", "ytmusic"]
MatchStatus = Literal["exact", "matched", "ambiguous", "not_found", "unavailable"]
SearchIntentKind = Literal["isrc", "title_artist", "title"]
MATCHER_VERSION = "phase4-v1"
VersionTag = Literal[
    "live",
    "remix",
    "edit",
    "acoustic",
    "instrumental",
    "acapella",
    "cover",
    "karaoke",
    "sped_up",
    "slowed",
    "remaster",
]


def normalize_text(value: str) -> str:
    """Canonicalize Unicode text to a stable, idempotent token string."""
    decomposed = unicodedata.normalize("NFKD", value)
    folded = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    ).casefold()
    return " ".join(re.findall(r"[^\W_]+", folded, flags=re.UNICODE))


def normalize_tokens(value: str) -> tuple[str, ...]:
    """Return case/accent-insensitive Unicode tokens with real boundaries."""
    normalized = normalize_text(value)
    return tuple(normalized.split()) if normalized else ()


def extract_version_tags(title: str, version: str | None = None) -> frozenset[VersionTag]:
    tokens = normalize_tokens(" ".join(part for part in (title, version) if part))
    token_set = set(tokens)
    tags: set[VersionTag] = set()
    direct: dict[str, VersionTag] = {
        "live": "live",
        "remix": "remix",
        "edit": "edit",
        "acoustic": "acoustic",
        "instrumental": "instrumental",
        "acapella": "acapella",
        "cover": "cover",
        "karaoke": "karaoke",
        "slowed": "slowed",
        "remaster": "remaster",
        "remastered": "remaster",
    }
    for token, tag in direct.items():
        if token in token_set:
            tags.add(tag)
    pairs = set(zip(tokens, tokens[1:]))
    if ("sped", "up") in pairs:
        tags.add("sped_up")
    if ("a", "cappella") in pairs:
        tags.add("acapella")
    return frozenset(tags)


_ARTIST_STOPWORDS = frozenset({"the", "music", "official", "records", "topic"})


def _core_title_tokens(title: str) -> tuple[str, ...]:
    def discard_metadata(match: re.Match[str]) -> str:
        content = match.group(1)
        tokens = set(normalize_tokens(content))
        if tokens & {"feat", "featuring", "ft"} or extract_version_tags(content):
            return " "
        return match.group(0)

    core = re.sub(r"[\[(]([^\])]+)[\])]", discard_metadata, title)
    return normalize_tokens(core)


def _token_similarity(left: tuple[str, ...], right: tuple[str, ...]) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    left_set, right_set = set(left), set(right)
    jaccard = len(left_set & right_set) / len(left_set | right_set)
    sequence = SequenceMatcher(None, " ".join(left), " ".join(right)).ratio()
    return round((jaccard + sequence) / 2, 6)


def _artist_tokens(artists: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        token
        for artist in artists
        for token in normalize_tokens(artist)
        if token not in _ARTIST_STOPWORDS
    )


def _artist_similarity(source: "TrackIdentity", candidate: "CatalogTrack") -> float | None:
    source_tokens = _artist_tokens(source.artists + source.featured_artists)
    candidate_tokens = _artist_tokens(candidate.artists + candidate.featured_artists)
    if not source_tokens or not candidate_tokens:
        return None
    combined_score = _token_similarity(source_tokens, candidate_tokens)
    if not source.artists or not candidate.artists:
        return combined_score

    source_primary = _artist_tokens(source.artists[:1])
    candidate_primary = _artist_tokens(candidate.artists[:1])
    if not source_primary or not candidate_primary:
        return combined_score
    primary_score = _token_similarity(source_primary, candidate_primary)
    if primary_score < 0.5:
        return primary_score
    return round(0.8 * primary_score + 0.2 * combined_score, 6)


def _normalize_isrc(value: str | None) -> str | None:
    if not value:
        return None
    normalized = "".join(character for character in value.upper() if character.isalnum())
    return normalized or None


@dataclass(frozen=True)
class MatchEvidence:
    title_score: float
    artist_score: float | None
    duration_score: float | None
    isrc_match: bool | None
    version_compatible: bool
    evidence_families: tuple[str, ...]
    contradictions: tuple[str, ...]


def build_match_evidence(
    source: "TrackIdentity", candidate: "CatalogTrack"
) -> MatchEvidence:
    title_score = _token_similarity(
        _core_title_tokens(source.title), _core_title_tokens(candidate.title)
    )
    artist_score = _artist_similarity(source, candidate)

    source_duration = source.duration_ms or 0
    candidate_duration = candidate.duration_ms or 0
    duration_score: float | None = None
    duration_conflict = False
    if source_duration > 0 and candidate_duration > 0:
        difference = abs(source_duration - candidate_duration)
        duration_score = round(max(0.0, 1.0 - difference / 30_000), 6)
        duration_conflict = difference > max(30_000, source_duration * 0.15)

    source_isrc = _normalize_isrc(source.isrc)
    candidate_isrc = _normalize_isrc(candidate.isrc)
    isrc_match = (
        source_isrc == candidate_isrc if source_isrc and candidate_isrc else None
    )
    source_versions = extract_version_tags(source.title, source.version)
    candidate_versions = extract_version_tags(candidate.title, candidate.version)
    version_compatible = source_versions == candidate_versions

    contradictions: list[str] = []
    if isrc_match is False:
        contradictions.append("isrc")
    if not version_compatible:
        contradictions.append("version")
    if duration_conflict:
        contradictions.append("duration")

    families: list[str] = []
    if isrc_match:
        families.append("isrc")
    if title_score >= 0.8:
        families.append("title")
    if artist_score is not None and artist_score >= 0.75:
        families.append("artist")
    if duration_score is not None and duration_score >= 0.75:
        families.append("duration")
    if source_versions and version_compatible:
        families.append("version")

    return MatchEvidence(
        title_score=title_score,
        artist_score=artist_score,
        duration_score=duration_score,
        isrc_match=isrc_match,
        version_compatible=version_compatible,
        evidence_families=tuple(families),
        contradictions=tuple(contradictions),
    )


@dataclass(frozen=True)
class TrackIdentity:
    provider: Provider
    native_id: str
    title: str
    artists: tuple[str, ...]
    duration_ms: int | None = None
    isrc: str | None = None
    version: str | None = None
    featured_artists: tuple[str, ...] = ()
    album: str | None = None
    track_number: int | None = None
    year: int | None = None
    metadata_quality: Literal["high", "standard", "low"] = "standard"


@dataclass(frozen=True)
class CatalogTrack(TrackIdentity):
    pass


@dataclass(frozen=True)
class CatalogCapabilities:
    supports_isrc_search: bool = False


@dataclass(frozen=True)
class SearchIntent:
    kind: SearchIntentKind
    source: TrackIdentity
    budget: int = 25
    _instrumentation: _SearchInstrumentation | None = field(
        default=None, repr=False, compare=False
    )

    def _record_sdk_call(self) -> None:
        """Record one adapter-visible SDK invocation, not hidden HTTP fan-out."""
        if self._instrumentation is not None:
            self._instrumentation.record_sdk_call()


class _SearchInstrumentation:
    def __init__(self) -> None:
        self._sdk_calls = 0
        self._lock = Lock()

    def record_sdk_call(self) -> None:
        with self._lock:
            self._sdk_calls += 1

    @property
    def sdk_calls(self) -> int:
        with self._lock:
            return self._sdk_calls


class CatalogAdapter(Protocol):
    provider: Provider
    capabilities: CatalogCapabilities

    async def search(self, intent: SearchIntent) -> Sequence[CatalogTrack]: ...


class CatalogUnavailableError(RuntimeError):
    """The catalog could not answer, so no matching decision is possible."""


@dataclass(frozen=True)
class RankedCandidate:
    track: CatalogTrack
    score: float
    evidence: MatchEvidence


@dataclass(frozen=True)
class PrecisionFirstPolicy:
    """Phase 4 calibrated policy (see calibration-report.v1.json).

    Weights and gates are the frozen result of the exhaustive grid search
    against ``corpus.train.v1.json``, validated on the held-out
    ``corpus.v1.json``. Changing them requires re-running
    ``tools.calibrate_matching`` and bumping :data:`MATCHER_VERSION`.
    """

    title_weight: float = 0.45
    artist_weight: float = 0.35
    duration_weight: float = 0.2
    minimum_score: float = 0.9
    minimum_title_score: float = 0.88
    minimum_artist_score: float = 0.85
    minimum_margin: float = 0.1
    minimum_evidence_families: int = 2

    def score(self, evidence: MatchEvidence) -> float:
        weighted = [(evidence.title_score, self.title_weight)]
        if evidence.artist_score is not None:
            weighted.append((evidence.artist_score, self.artist_weight))
        if evidence.duration_score is not None:
            weighted.append((evidence.duration_score, self.duration_weight))
        total_weight = sum(weight for _, weight in weighted)
        score = sum(value * weight for value, weight in weighted) / total_weight
        return round(min(1.0, max(0.0, score)), 6)

    def is_plausible(self, ranked: RankedCandidate) -> bool:
        evidence = ranked.evidence
        if evidence.contradictions or evidence.title_score < 0.8:
            return False
        return evidence.artist_score is None or evidence.artist_score >= 0.5

    def accepts(self, ranked: RankedCandidate) -> bool:
        evidence = ranked.evidence
        return (
            not evidence.contradictions
            and ranked.score >= self.minimum_score
            and evidence.title_score >= self.minimum_title_score
            and evidence.artist_score is not None
            and evidence.artist_score >= self.minimum_artist_score
            and len(evidence.evidence_families) >= self.minimum_evidence_families
        )


@dataclass(frozen=True)
class MatchDecision:
    status: MatchStatus
    selected: CatalogTrack | None
    alternatives: tuple[RankedCandidate, ...] = ()
    evidence: MatchEvidence | None = None
    strategy: str | None = None
    matcher_version: str = MATCHER_VERSION
    top1_score: float | None = None
    margin: float | None = None


class InMemoryCatalogAdapter:
    """Deterministic catalog adapter for exercising the engine seam."""

    def __init__(
        self,
        provider: Provider,
        tracks: Sequence[CatalogTrack],
        *,
        capabilities: CatalogCapabilities | None = None,
        unavailable: bool = False,
    ) -> None:
        self.provider = provider
        self._tracks = tuple(tracks)
        self.capabilities = capabilities or CatalogCapabilities()
        self._unavailable = unavailable

    async def search(self, intent: SearchIntent) -> Sequence[CatalogTrack]:
        if self._unavailable:
            raise CatalogUnavailableError(f"{self.provider} catalog unavailable")
        if intent.kind == "isrc":
            source_isrc = _normalize_isrc(intent.source.isrc)
            return tuple(
                track
                for track in self._tracks
                if source_isrc and _normalize_isrc(track.isrc) == source_isrc
            )[: intent.budget]
        return self._tracks[: intent.budget]


class TrackMatchingEngine:
    def __init__(
        self,
        adapters: dict[Provider, CatalogAdapter],
        policy: PrecisionFirstPolicy | None = None,
        *,
        cache: MatchCacheV2 | None = None,
        telemetry: MatchTelemetryCollector | None = None,
    ) -> None:
        self._adapters = adapters
        self._policy = policy or PrecisionFirstPolicy()
        self._cache = cache
        self._telemetry = telemetry

    async def find_match(
        self, source_track: TrackIdentity, target_provider: Provider
    ) -> MatchDecision:
        started = perf_counter()
        instrumentation = _SearchInstrumentation()
        cache_key = self._cache_key(source_track, target_provider)
        if self._cache is not None:
            lookup = self._cache.lookup(cache_key)
            if lookup.state in ("hit", "retry_later") and lookup.record is not None:
                decision = _decision_from_cache_record(lookup.record)
                self._record_observation(
                    source_track=source_track,
                    target_provider=target_provider,
                    decision=decision,
                    unique_candidates=int(
                        lookup.record.evidence.get(
                            "unique_candidates", len(decision.alternatives)
                        )
                    ),
                    sdk_calls=0,
                    started=started,
                    stop_reason=(
                        "cache_hit"
                        if lookup.state == "hit"
                        else "cache_retry_later"
                    ),
                )
                return decision

        decision, unique_candidates, stop_reason = await self._search_catalog(
            source_track, target_provider, instrumentation
        )
        self._store_decision(
            cache_key,
            decision,
            unique_candidates=unique_candidates,
        )
        self._record_observation(
            source_track=source_track,
            target_provider=target_provider,
            decision=decision,
            unique_candidates=unique_candidates,
            sdk_calls=instrumentation.sdk_calls,
            started=started,
            stop_reason=stop_reason,
        )
        return decision

    async def _search_catalog(
        self,
        source_track: TrackIdentity,
        target_provider: Provider,
        instrumentation: _SearchInstrumentation,
    ) -> tuple[MatchDecision, int, str]:
        unique_seen: set[tuple[Provider, str]] = set()

        adapter = self._adapters[target_provider]
        if source_track.isrc and adapter.capabilities.supports_isrc_search:
            try:
                exact_candidates = await adapter.search(
                    SearchIntent(
                        "isrc",
                        source_track,
                        _instrumentation=instrumentation,
                    )
                )
            except CatalogUnavailableError:
                return (
                    MatchDecision("unavailable", None, strategy="isrc"),
                    len(unique_seen),
                    "catalog_unavailable",
                )
            unique_seen.update(
                (candidate.provider, candidate.native_id)
                for candidate in exact_candidates
            )
            for candidate in exact_candidates:
                evidence = build_match_evidence(source_track, candidate)
                if evidence.isrc_match:
                    ranked = RankedCandidate(candidate, 1.0, evidence)
                    return (
                        MatchDecision(
                            "exact",
                            candidate,
                            (ranked,),
                            evidence,
                            "isrc",
                            top1_score=1.0,
                            margin=1.0,
                        ),
                        len(unique_seen),
                        "isrc_exact",
                    )
        unique_candidates: dict[tuple[Provider, str], CatalogTrack] = {}
        strategies: tuple[SearchIntentKind, ...] = (
            ("title_artist", "title") if source_track.artists else ("title",)
        )
        for strategy_index, strategy in enumerate(strategies):
            try:
                candidates = await adapter.search(
                    SearchIntent(
                        strategy,
                        source_track,
                        _instrumentation=instrumentation,
                    )
                )
            except CatalogUnavailableError:
                return (
                    MatchDecision("unavailable", None, strategy=strategy),
                    len(unique_seen),
                    "catalog_unavailable",
                )
            for candidate in candidates:
                unique_candidates.setdefault(
                    (candidate.provider, candidate.native_id), candidate
                )
                unique_seen.add((candidate.provider, candidate.native_id))
            for candidate in sorted(
                unique_candidates.values(),
                key=lambda track: (track.provider, track.native_id),
            ):
                evidence = build_match_evidence(source_track, candidate)
                if evidence.isrc_match:
                    exact = RankedCandidate(candidate, 1.0, evidence)
                    return (
                        MatchDecision(
                            "exact",
                            candidate,
                            (exact,),
                            evidence,
                            strategy,
                            top1_score=1.0,
                            margin=1.0,
                        ),
                        len(unique_seen),
                        "metadata_isrc_exact",
                    )
            ranked = sorted(
                (
                    RankedCandidate(
                        candidate,
                        self._policy.score(evidence),
                        evidence,
                    )
                    for candidate in unique_candidates.values()
                    for evidence in [build_match_evidence(source_track, candidate)]
                ),
                key=lambda row: (-row.score, row.track.provider, row.track.native_id),
            )
            alternatives = tuple(ranked[:3])
            plausible = [row for row in ranked if self._policy.is_plausible(row)]
            has_fallback = strategy_index + 1 < len(strategies)
            if not plausible:
                if has_fallback:
                    continue
                exhausted_strategy = ">".join(strategies)
                return (
                    MatchDecision(
                        "not_found", None, alternatives, strategy=exhausted_strategy
                    ),
                    len(unique_seen),
                    "strategy_exhausted",
                )

            top = plausible[0]
            margin = round(
                top.score - plausible[1].score if len(plausible) > 1 else 1.0,
                6,
            )
            if self._policy.accepts(top) and margin >= self._policy.minimum_margin:
                return (
                    MatchDecision(
                        "matched",
                        top.track,
                        alternatives,
                        top.evidence,
                        strategy,
                        top1_score=top.score,
                        margin=margin,
                    ),
                    len(unique_seen),
                    "accepted",
                )
            if has_fallback:
                continue
            return (
                MatchDecision(
                    "ambiguous",
                    None,
                    alternatives,
                    top.evidence,
                    strategy,
                    top1_score=top.score,
                    margin=margin,
                ),
                len(unique_seen),
                (
                    "margin_below_threshold"
                    if self._policy.accepts(top)
                    else "insufficient_evidence"
                ),
            )
        raise AssertionError("search strategy must contain at least one intent")

    def _cache_key(
        self, source_track: TrackIdentity, target_provider: Provider
    ) -> MatchKey:
        from ...infrastructure.matching_cache_v2 import MatchKey, source_fingerprint

        return MatchKey(
            source_provider=source_track.provider,
            source_id=source_track.native_id,
            target_provider=target_provider,
            matcher_version=MATCHER_VERSION,
            source_fingerprint=source_fingerprint(
                _source_fingerprint_metadata(source_track)
            ),
        )

    def _store_decision(
        self,
        cache_key: MatchKey,
        decision: MatchDecision,
        *,
        unique_candidates: int,
    ) -> None:
        if self._cache is not None and decision.status in (
            "exact",
            "matched",
            "ambiguous",
            "not_found",
        ):
            from ...infrastructure.matching_cache_v2 import MatchCacheRecord

            self._cache.store(
                cache_key,
                MatchCacheRecord(
                    status=decision.status,
                    target_id=decision.selected.native_id if decision.selected else None,
                    evidence={
                        "selected": _track_to_mapping(decision.selected),
                        "decision": _evidence_to_mapping(decision.evidence),
                        "top1_score": decision.top1_score,
                        "margin": decision.margin,
                        "unique_candidates": unique_candidates,
                    },
                    candidates=tuple(
                        _ranked_candidate_to_mapping(candidate)
                        for candidate in decision.alternatives
                    ),
                    strategy=decision.strategy,
                ),
            )

    def _record_observation(
        self,
        *,
        source_track: TrackIdentity,
        target_provider: Provider,
        decision: MatchDecision,
        unique_candidates: int,
        sdk_calls: int,
        started: float,
        stop_reason: str,
    ) -> None:
        if self._telemetry is None:
            return
        self._telemetry.record(
            source_track=source_track,
            target_provider=target_provider,
            decision=decision,
            unique_candidates=unique_candidates,
            latency_ms=(perf_counter() - started) * 1000,
            stop_reason=stop_reason,
            sdk_calls=sdk_calls,
        )


def _source_fingerprint_metadata(track: TrackIdentity) -> dict[str, object]:
    return {
        "title": track.title,
        "artists": list(track.artists),
        "featured_artists": list(track.featured_artists),
        "duration_ms": track.duration_ms,
        "isrc": track.isrc,
        "version": track.version,
        "album": track.album,
        "track_number": track.track_number,
        "year": track.year,
        "metadata_quality": track.metadata_quality,
    }


def _track_to_mapping(track: TrackIdentity | None) -> dict[str, object] | None:
    if track is None:
        return None
    return {
        "provider": track.provider,
        "native_id": track.native_id,
        "title": track.title,
        "artists": list(track.artists),
        "featured_artists": list(track.featured_artists),
        "duration_ms": track.duration_ms,
        "isrc": track.isrc,
        "version": track.version,
        "album": track.album,
        "track_number": track.track_number,
        "year": track.year,
        "metadata_quality": track.metadata_quality,
    }


def _track_from_mapping(payload: Mapping[str, Any]) -> CatalogTrack:
    return CatalogTrack(
        provider=cast(Provider, payload["provider"]),
        native_id=str(payload["native_id"]),
        title=str(payload["title"]),
        artists=tuple(str(artist) for artist in payload["artists"]),
        featured_artists=tuple(
            str(artist) for artist in payload.get("featured_artists", ())
        ),
        duration_ms=cast(int | None, payload.get("duration_ms")),
        isrc=cast(str | None, payload.get("isrc")),
        version=cast(str | None, payload.get("version")),
        album=cast(str | None, payload.get("album")),
        track_number=cast(int | None, payload.get("track_number")),
        year=cast(int | None, payload.get("year")),
        metadata_quality=cast(Any, payload.get("metadata_quality", "standard")),
    )


def _evidence_to_mapping(
    evidence: MatchEvidence | None,
) -> dict[str, object] | None:
    if evidence is None:
        return None
    return {
        "title_score": evidence.title_score,
        "artist_score": evidence.artist_score,
        "duration_score": evidence.duration_score,
        "isrc_match": evidence.isrc_match,
        "version_compatible": evidence.version_compatible,
        "evidence_families": list(evidence.evidence_families),
        "contradictions": list(evidence.contradictions),
    }


def _evidence_from_mapping(payload: Mapping[str, Any] | None) -> MatchEvidence | None:
    if payload is None:
        return None
    return MatchEvidence(
        title_score=float(payload["title_score"]),
        artist_score=cast(float | None, payload.get("artist_score")),
        duration_score=cast(float | None, payload.get("duration_score")),
        isrc_match=cast(bool | None, payload.get("isrc_match")),
        version_compatible=bool(payload["version_compatible"]),
        evidence_families=tuple(payload.get("evidence_families", ())),
        contradictions=tuple(payload.get("contradictions", ())),
    )


def _ranked_candidate_to_mapping(candidate: RankedCandidate) -> dict[str, object]:
    return {
        "track": _track_to_mapping(candidate.track),
        "score": candidate.score,
        "evidence": _evidence_to_mapping(candidate.evidence),
    }


def _ranked_candidate_from_mapping(payload: Mapping[str, Any]) -> RankedCandidate:
    evidence = _evidence_from_mapping(cast(Mapping[str, Any], payload["evidence"]))
    if evidence is None:
        raise ValueError("cached ranked candidates require evidence")
    return RankedCandidate(
        track=_track_from_mapping(cast(Mapping[str, Any], payload["track"])),
        score=float(payload["score"]),
        evidence=evidence,
    )


def _decision_from_cache_record(record: Any) -> MatchDecision:
    selected_payload = record.evidence.get("selected")
    evidence_payload = record.evidence.get("decision")
    return MatchDecision(
        status=record.status,
        selected=(
            _track_from_mapping(selected_payload) if selected_payload is not None else None
        ),
        alternatives=tuple(
            _ranked_candidate_from_mapping(candidate)
            for candidate in record.candidates
        ),
        evidence=_evidence_from_mapping(evidence_payload),
        strategy=record.strategy,
        top1_score=record.evidence.get("top1_score"),
        margin=record.evidence.get("margin"),
    )


def _score_evidence(evidence: MatchEvidence) -> float:
    """Backwards-compatible helper delegating to the default policy weights."""
    return PrecisionFirstPolicy().score(evidence)
