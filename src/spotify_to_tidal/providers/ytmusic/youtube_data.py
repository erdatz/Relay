"""Official YouTube Data API adapter with the small surface Relay consumes.

The rest of the application works with the response shape exposed by
``ytmusicapi``.  This adapter translates documented YouTube resources into
that shape so the matching and sync services stay provider-agnostic.
"""

from __future__ import annotations

import re
from typing import Any

import requests


_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?T(?:(?P<hours>\d+)H)?"
    r"(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?$"
)


def _duration_seconds(raw: str | None) -> int:
    match = _DURATION_RE.match(raw or "")
    if not match:
        return 0
    values = {key: int(value or 0) for key, value in match.groupdict().items()}
    return (
        values["days"] * 86400
        + values["hours"] * 3600
        + values["minutes"] * 60
        + values["seconds"]
    )


def _track_from_video(item: dict) -> dict:
    snippet = item.get("snippet") or {}
    artist = snippet.get("channelTitle") or snippet.get("videoOwnerChannelTitle") or ""
    artist = re.sub(r"\s+-\s+Topic$", "", artist, flags=re.IGNORECASE).strip()
    return {
        "videoId": item.get("id", ""),
        "title": snippet.get("title", "(untitled)"),
        "artists": [{"name": artist}] if artist else [],
        "album": None,
        "duration_seconds": _duration_seconds(
            (item.get("contentDetails") or {}).get("duration")
        ),
    }


class YouTubeDataSession:
    """Read-only YouTube library client backed by YouTube Data API v3."""

    API_ROOT = "https://www.googleapis.com/youtube/v3"

    def __init__(
        self,
        access_token: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 30.0,
    ) -> None:
        if not access_token:
            raise ValueError("A YouTube access token is required")
        self._access_token = access_token
        self._session = session or requests.Session()
        self._timeout = timeout

    def _list_pages(self, resource: str, params: dict[str, Any]):
        page_token: str | None = None
        while True:
            page_params = dict(params)
            if page_token:
                page_params["pageToken"] = page_token
            payload = self._get_payload(resource, page_params)
            yield from payload.get("items", []) or []
            page_token = payload.get("nextPageToken")
            if not page_token:
                return

    def _get_payload(self, resource: str, params: dict[str, Any]) -> dict:
        response = self._session.get(
            f"{self.API_ROOT}/{resource}",
            params=params,
            headers={"Authorization": f"Bearer {self._access_token}"},
            timeout=self._timeout,
        )
        response.raise_for_status()
        return response.json()

    def _get_items(self, resource: str, params: dict[str, Any]) -> list[dict]:
        return list(self._get_payload(resource, params).get("items", []) or [])

    def _hydrate_playlist_items(self, playlist_items: list[dict]) -> list[dict]:
        ids = [
            (item.get("contentDetails") or {}).get("videoId")
            or ((item.get("snippet") or {}).get("resourceId") or {}).get("videoId")
            for item in playlist_items
        ]
        ids = [video_id for video_id in ids if video_id]
        videos: dict[str, dict] = {}
        for start in range(0, len(ids), 50):
            batch = ids[start : start + 50]
            for video in self._get_items(
                "videos",
                {
                    "part": "snippet,contentDetails",
                    "id": ",".join(batch),
                    "maxResults": 50,
                },
            ):
                videos[video.get("id", "")] = video

        tracks: list[dict] = []
        for item in playlist_items:
            snippet = item.get("snippet") or {}
            video_id = (item.get("contentDetails") or {}).get("videoId") or (
                snippet.get("resourceId") or {}
            ).get("videoId")
            if not video_id:
                continue
            video = videos.get(video_id)
            if video is None:
                video = {
                    "id": video_id,
                    "snippet": {
                        "title": snippet.get("title", "(unavailable)"),
                        "channelTitle": snippet.get("videoOwnerChannelTitle", ""),
                    },
                    "contentDetails": {},
                }
            tracks.append(_track_from_video(video))
        return tracks

    def get_library_playlists(self, limit: int | None = None) -> list[dict]:
        playlists: list[dict] = []
        for item in self._list_pages(
            "playlists",
            {
                "part": "snippet,contentDetails",
                "mine": "true",
                "maxResults": 50,
            },
        ):
            playlists.append(
                {
                    "playlistId": item.get("id", ""),
                    "title": (item.get("snippet") or {}).get("title", "(untitled)"),
                    "count": (item.get("contentDetails") or {}).get("itemCount", 0),
                }
            )
            if limit is not None and len(playlists) >= limit:
                break
        return playlists

    def get_liked_songs(self, limit: int | None = None) -> dict:
        tracks: list[dict] = []
        page_token: str | None = None
        total: int | None = None
        while True:
            params: dict[str, Any] = {
                "part": "snippet,contentDetails",
                "myRating": "like",
                "maxResults": 50,
            }
            if page_token:
                params["pageToken"] = page_token
            payload = self._get_payload("videos", params)
            if total is None:
                raw_total = (payload.get("pageInfo") or {}).get("totalResults")
                total = int(raw_total) if raw_total is not None else None
            for item in payload.get("items", []) or []:
                tracks.append(_track_from_video(item))
                if limit is not None and len(tracks) >= limit:
                    break
            if limit is not None and len(tracks) >= limit:
                break
            page_token = payload.get("nextPageToken")
            if not page_token:
                break
        return {"trackCount": total if total is not None else len(tracks), "tracks": tracks}

    def get_playlist(self, playlist_id: str, limit: int | None = None) -> dict:
        details = self._get_items(
            "playlists",
            {
                "part": "snippet,contentDetails",
                "id": playlist_id,
                "maxResults": 1,
            },
        )
        if not details:
            raise RuntimeError(f"YouTube playlist not found: {playlist_id}")
        detail = details[0]
        playlist_items: list[dict] = []
        for item in self._list_pages(
            "playlistItems",
            {
                "part": "snippet,contentDetails",
                "playlistId": playlist_id,
                "maxResults": 50,
            },
        ):
            playlist_items.append(item)
            if limit is not None and len(playlist_items) >= limit:
                break

        return {
            "id": detail.get("id", playlist_id),
            "playlistId": detail.get("id", playlist_id),
            "title": (detail.get("snippet") or {}).get("title", "(untitled)"),
            "trackCount": (detail.get("contentDetails") or {}).get(
                "itemCount", len(playlist_items)
            ),
            "tracks": self._hydrate_playlist_items(playlist_items),
        }
