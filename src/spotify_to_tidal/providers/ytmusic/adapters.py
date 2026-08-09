"""Convert a YT Music track dict into the SpotifyTrack shape.

This adapter is what lets us reuse the same Tidal matcher for both
Spotify and YouTube Music sources — :func:`ytmusic_track_to_spotify_dict`
maps the YT Music fields onto the Spotify Web API JSON shape, with
sensible empty defaults for fields that don't exist on YouTube Music
(notably ``external_ids`` since YT Music has no ISRC).
"""

from __future__ import annotations

from typing import Any

from ...domain.models.spotify_types import SpotifyTrack

__all__ = ["ytmusic_track_to_spotify_dict"]


def ytmusic_track_to_spotify_dict(track: dict[str, Any]) -> SpotifyTrack:
    """Adapt a YT Music track dict to the ``SpotifyTrack`` TypedDict shape."""
    artists_raw = track.get("artists") or []
    artists = [
        {"name": a.get("name", ""), "id": a.get("id", "")}
        for a in artists_raw
        if a.get("name")
    ]
    album_raw = track.get("album") or {}
    album_artists = [
        {"name": a.get("name", ""), "id": a.get("id", "")}
        for a in (album_raw.get("artists") or [])
        if a.get("name")
    ]
    thumbnails = track.get("thumbnails") or []
    images = [
        {
            "url": t.get("url", ""),
            "height": t.get("height", 0) or 0,
            "width": t.get("width", 0) or 0,
        }
        for t in thumbnails
    ]
    video_id = track.get("videoId", "") or ""
    return {  # type: ignore[return-value]
        "id": video_id,
        "name": track.get("title", "Unknown") or "Unknown",
        "artists": artists,
        "album": {
            "name": album_raw.get("name", "") or "",
            "artists": album_artists,
            "album_type": "album",
            "total_tracks": 0,
            "available_markets": [],
            "external_urls": {},
            "href": "",
            "id": album_raw.get("id", "") or "",
            "images": images,
            "release_date": str(track.get("year", "") or ""),
            "release_date_precision": "year",
            "type": "album",
            "uri": "",
        },
        "duration_ms": int(track.get("duration_seconds") or 0) * 1000,
        "external_ids": {},
        "external_urls": {
            "youtube": f"https://music.youtube.com/watch?v={video_id}",
        },
        "is_playable": bool(track.get("isAvailable", True)),
        "popularity": 0,
        "preview_url": None,
        "track_number": int(track.get("trackNumber") or 0),
        "disc_number": 0,
        "available_markets": [],
        "href": "",
        "uri": f"ytmusic:track:{video_id}",
        "type": "track",
        "linked_from": {},
        "restrictions": None,
    }
