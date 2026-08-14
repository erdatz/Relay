"""Matching algorithms.

This package only depends on :mod:`spotify_to_tidal.domain.models` and
the Python standard library. All Spotify / Tidal / YouTube Music typing
is treated as opaque dicts, which makes the algorithms trivial to unit
test (no network mocks, no third-party clients).

* :mod:`.text` — normalisation, tokenisation, fuzzy ratio
* :mod:`.spotify_tidal` — Spotify→Tidal scoring (ISRC-aware, name+artist+duration)
* :mod:`.ytmusic_tidal` — YouTube Music→Tidal scoring (no ISRC, junk-aware)
* :mod:`.junk_filter` — karaoke / 8D audio / nightcore / … detection
"""

from .junk_filter import JUNK_PATTERNS, contains_any_junk, is_junk_title
from .text import (
    canonicalize_text,
    compact_text,
    fuzzy_ratio,
    norm_tokens,
    normalize,
    simple,
)
from .telemetry import (
    MatchObservation,
    MatchTelemetryCollector,
    MatchTelemetrySnapshot,
)

__all__ = [
    "JUNK_PATTERNS",
    "MatchObservation",
    "MatchTelemetryCollector",
    "MatchTelemetrySnapshot",
    "canonicalize_text",
    "compact_text",
    "contains_any_junk",
    "fuzzy_ratio",
    "is_junk_title",
    "norm_tokens",
    "normalize",
    "simple",
]
