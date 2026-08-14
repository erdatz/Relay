"""Typed, derived configuration values.

``AppConfig`` (loader.py) exposes raw accessors over the parsed YAML dict.
Anything that *derives* values from the raw config — like the YT Music
governor ceilings, which inherit from the top-level tuning with a safety
cap and can be overridden per-key by the ``ytmusic`` block — lives here as
a typed object, so the derivation is testable in one place and callers
receive a concrete shape instead of ad-hoc properties.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class YtmusicTuning:
    """Derived YT Music governor tuning.

    * ``max_concurrency`` — maximum in-flight Tidal calls for YT matching
      (top-level ``max_concurrency`` inherited but capped at 4; the
      ``ytmusic.tidal_max_concurrency`` key overrides it).
    * ``rate_limit`` — initial/maximum Tidal request rate used by the
      adaptive governor (top-level ``rate_limit`` inherited but capped at
      4.0; the ``ytmusic.tidal_rate_limit`` key overrides it).

    Invalid or non-positive override values fall back to the inherited
    (capped) defaults instead of failing — same semantics as the legacy
    properties this object replaces.
    """

    max_concurrency: int
    rate_limit: float

    @classmethod
    def from_config(cls, config) -> "YtmusicTuning":
        """Derive the tuning from a raw config accessor (``AppConfig``)."""
        inherited_concurrency = min(max(config.max_concurrency, 1), 4)
        inherited_rate = min(max(float(config.rate_limit), 1.0), 4.0)

        raw_concurrency = config.ytmusic.get(
            "tidal_max_concurrency", inherited_concurrency
        )
        try:
            value = int(raw_concurrency)
        except (TypeError, ValueError):
            value = inherited_concurrency
        max_concurrency = value if value > 0 else inherited_concurrency

        raw_rate = config.ytmusic.get("tidal_rate_limit", inherited_rate)
        try:
            value = float(raw_rate)
        except (TypeError, ValueError):
            value = inherited_rate
        rate_limit = value if value > 0 else inherited_rate

        return cls(max_concurrency=max_concurrency, rate_limit=rate_limit)
