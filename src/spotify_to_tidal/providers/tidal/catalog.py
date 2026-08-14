"""Tidal implementation of the provider-neutral catalog seam."""

from __future__ import annotations

import asyncio
from typing import Any

import requests
import tidalapi
from tidalapi.exceptions import (
    AuthenticationError,
    InvalidISRC,
    ObjectNotFound,
    TooManyRequests,
)

from ...domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
)


class TidalCatalogAdapter:
    """Translate each catalog intent to one observable tidalapi invocation."""

    provider = "tidal"
    capabilities = CatalogCapabilities(supports_isrc_search=True)

    def __init__(self, tidal: tidalapi.Session) -> None:
        self._tidal = tidal

    async def search(self, intent: SearchIntent) -> list[CatalogTrack]:
        if intent.budget <= 0:
            return []
        try:
            if intent.kind == "isrc" and intent.source.isrc:
                try:
                    intent._record_sdk_call()
                    tracks = await asyncio.to_thread(
                        self._tidal.get_tracks_by_isrc, intent.source.isrc
                    )
                except ObjectNotFound:
                    tracks = []
            else:
                intent._record_sdk_call()
                payload = await asyncio.to_thread(
                    self._tidal.search,
                    _query_for(intent),
                    models=[tidalapi.media.Track],
                    limit=intent.budget,
                )
                tracks = payload.get("tracks") or []
        except (
            requests.RequestException,
            AuthenticationError,
            TooManyRequests,
            InvalidISRC,
        ) as error:
            raise CatalogUnavailableError("Tidal catalog unavailable") from error
        return [
            _to_catalog_track(track)
            for track in tracks[: intent.budget]
            if getattr(track, "id", None)
        ]


def _query_for(intent: SearchIntent) -> str:
    source = intent.source
    if intent.kind == "title_artist" and source.artists:
        return f"{source.title} {source.artists[0]}"
    return source.title


def _to_catalog_track(track: Any) -> CatalogTrack:
    album = getattr(track, "album", None)
    return CatalogTrack(
        provider="tidal",
        native_id=str(getattr(track, "id", "")),
        title=str(getattr(track, "name", None) or getattr(track, "title", "")),
        artists=tuple(
            str(artist.name)
            for artist in getattr(track, "artists", []) or []
            if getattr(artist, "name", None)
        ),
        duration_ms=_duration_ms(getattr(track, "duration", None)),
        isrc=getattr(track, "isrc", None),
        version=getattr(track, "version", None),
        album=getattr(album, "name", None),
        track_number=_positive_int(
            getattr(track, "track_num", None)
            or getattr(track, "track_number", None)
        ),
        year=_year(getattr(album, "release_date", None)),
        metadata_quality="high",
    )


def _positive_int(value: Any) -> int | None:
    try:
        converted = int(value)
    except (TypeError, ValueError):
        return None
    return converted if converted > 0 else None


def _duration_ms(value: Any) -> int | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return round(seconds * 1000) if seconds > 0 else None


def _year(value: Any) -> int | None:
    if hasattr(value, "year"):
        return _positive_int(value.year)
    if isinstance(value, str) and len(value) >= 4:
        return _positive_int(value[:4])
    return None
