"""TypedDicts mirroring the Spotify Web API track shape.

These types are NOT a part of the internal domain — they are a literal
description of the dicts returned by ``spotipy``. They live here (rather
than in ``providers/spotify/``) because :mod:`spotify_to_tidal.domain.matching.spotify_tidal`
operates on this shape directly to avoid an extra conversion step.

The YouTube Music adapter (:func:`spotify_to_tidal.providers.ytmusic.adapters.ytmusic_track_to_spotify_dict`)
also targets this same shape so the same matcher can be reused.
"""

from __future__ import annotations

from typing import Dict, List, Literal, Mapping, Optional, TypedDict


class SpotifyImage(TypedDict):
    url: str
    height: int
    width: int


class SpotifyFollower(TypedDict):
    href: str
    total: int


class SpotifyArtist(TypedDict):
    external_urls: Mapping[str, str]
    followers: SpotifyFollower
    genres: List[str]
    href: str
    id: str
    images: List[SpotifyImage]
    name: str
    popularity: int
    type: str
    uri: str


class SpotifyAlbum(TypedDict):
    album_type: Literal["album", "single", "compilation"]
    total_tracks: int
    available_markets: List[str]
    external_urls: Dict[str, str]
    href: str
    id: str
    images: List[SpotifyImage]
    name: str
    release_date: str
    release_date_precision: Literal["year", "month", "day"]
    restrictions: Optional[Dict[Literal["reason"], str]]
    type: Literal["album"]
    uri: str
    artists: List[SpotifyArtist]


class SpotifyTrack(TypedDict):
    album: SpotifyAlbum
    artists: List[SpotifyArtist]
    available_markets: List[str]
    disc_number: int
    duration_ms: int
    explicit: bool
    external_ids: Dict[str, str]
    external_urls: Dict[str, str]
    href: str
    id: str
    is_playable: bool
    linked_from: Dict
    restrictions: Optional[Dict[Literal["reason"], str]]
    name: str
    popularity: int
    preview_url: str
    track_number: int
    type: Literal["track"]
    uri: str
