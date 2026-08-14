"""YouTube Music implementation of the provider-neutral catalog seam."""

from __future__ import annotations

import asyncio
from typing import Any

import requests
from ytmusicapi import YTMusic
from ytmusicapi.exceptions import YTMusicError

from ...domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
)


class YTMusicCatalogAdapter:
    """Translate catalog intents to ytmusicapi song searches."""

    provider = "ytmusic"
    capabilities = CatalogCapabilities(supports_isrc_search=False)

    def __init__(self, ytmusic: YTMusic) -> None:
        self._ytmusic = ytmusic

    async def search(self, intent: SearchIntent) -> list[CatalogTrack]:
        if intent.budget <= 0:
            return []
        try:
            intent._record_sdk_call()
            results = await asyncio.to_thread(
                self._ytmusic.search,
                _query_for(intent),
                filter="songs",
                limit=intent.budget,
            )
        except (requests.RequestException, YTMusicError) as error:
            raise CatalogUnavailableError(
                "YouTube Music catalog unavailable"
            ) from error
        return [
            _to_catalog_track(item)
            for item in results or []
            if item and item.get("videoId")
        ][: intent.budget]


def _query_for(intent: SearchIntent) -> str:
    source = intent.source
    if intent.kind == "title_artist" and source.artists:
        return f"{source.title} {source.artists[0]}"
    return source.title


def _to_catalog_track(track: dict[str, Any]) -> CatalogTrack:
    album = track.get("album") or {}
    return CatalogTrack(
        provider="ytmusic",
        native_id=str(track["videoId"]),
        title=str(track.get("title") or ""),
        artists=tuple(
            str(artist["name"])
            for artist in track.get("artists") or []
            if artist.get("name")
        ),
        duration_ms=_duration_ms(track),
        isrc=track.get("isrc"),
        version=track.get("version"),
        album=album.get("name") if isinstance(album, dict) else None,
        track_number=_positive_int(
            track.get("trackNumber") or track.get("track_number")
        ),
        year=_year(
            track.get("year")
            or (album.get("year") if isinstance(album, dict) else None)
        ),
        metadata_quality="standard",
    )


def _positive_int(value: Any) -> int | None:
    try:
        converted = int(value)
    except (TypeError, ValueError):
        return None
    return converted if converted > 0 else None


def _duration_ms(track: dict[str, Any]) -> int | None:
    duration_seconds = _positive_int(track.get("duration_seconds"))
    if duration_seconds is not None:
        return duration_seconds * 1000

    display_duration = track.get("duration")
    if not isinstance(display_duration, str):
        return None
    try:
        parts = [int(part) for part in display_duration.split(":")]
    except ValueError:
        return None
    if len(parts) == 2:
        minutes, seconds = parts
        total_seconds = minutes * 60 + seconds if 0 <= seconds < 60 else 0
    elif len(parts) == 3:
        hours, minutes, seconds = parts
        total_seconds = (
            hours * 3600 + minutes * 60 + seconds
            if 0 <= minutes < 60 and 0 <= seconds < 60
            else 0
        )
    else:
        return None
    return total_seconds * 1000 if total_seconds > 0 else None


def _year(value: Any) -> int | None:
    if hasattr(value, "year"):
        return _positive_int(value.year)
    if isinstance(value, str) and len(value) >= 4:
        return _positive_int(value[:4])
    return _positive_int(value)
