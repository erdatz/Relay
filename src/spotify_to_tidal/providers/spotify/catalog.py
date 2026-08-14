"""Spotify implementation of the provider-neutral catalog seam."""

from __future__ import annotations

import asyncio
from typing import Any

import spotipy
import requests
from spotipy.exceptions import SpotifyBaseException

from ...domain.matching.v2 import (
    CatalogCapabilities,
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
)


class SpotifyCatalogAdapter:
    """Translate catalog intents to Spotipy track searches."""

    provider = "spotify"
    capabilities = CatalogCapabilities(supports_isrc_search=True)

    def __init__(self, spotify: spotipy.Spotify) -> None:
        self._spotify = spotify

    async def search(self, intent: SearchIntent) -> list[CatalogTrack]:
        if intent.budget <= 0:
            return []
        query = _query_for(intent)
        try:
            intent._record_sdk_call()
            payload = await asyncio.to_thread(
                self._spotify.search,
                q=query,
                type="track",
                limit=intent.budget,
            )
        except (SpotifyBaseException, requests.RequestException) as error:
            raise CatalogUnavailableError("Spotify catalog unavailable") from error
        items = (payload.get("tracks") or {}).get("items") or []
        return [
            _to_catalog_track(item)
            for item in items[: intent.budget]
            if item and item.get("id")
        ]


def _query_for(intent: SearchIntent) -> str:
    source = intent.source
    if intent.kind == "isrc" and source.isrc:
        return f"isrc:{source.isrc}"
    title = f'track:"{source.title}"'
    if intent.kind == "title_artist" and source.artists:
        return f'{title} artist:"{source.artists[0]}"'
    return title


def _to_catalog_track(track: dict[str, Any]) -> CatalogTrack:
    album = track.get("album") or {}
    return CatalogTrack(
        provider="spotify",
        native_id=str(track.get("id") or ""),
        title=str(track.get("name") or ""),
        artists=tuple(
            str(artist["name"])
            for artist in track.get("artists") or []
            if artist.get("name")
        ),
        duration_ms=_positive_int(track.get("duration_ms")),
        isrc=(track.get("external_ids") or {}).get("isrc"),
        version=track.get("version"),
        album=album.get("name"),
        track_number=_positive_int(track.get("track_number")),
        year=_year(album.get("release_date")),
        metadata_quality="high",
    )


def _positive_int(value: Any) -> int | None:
    try:
        converted = int(value)
    except (TypeError, ValueError):
        return None
    return converted if converted > 0 else None


def _year(value: Any) -> int | None:
    if hasattr(value, "year"):
        return _positive_int(value.year)
    if isinstance(value, str) and len(value) >= 4:
        return _positive_int(value[:4])
    return None
