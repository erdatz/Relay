"""Behavioral tests for the official YouTube Data API adapter."""

from spotify_to_tidal.providers.ytmusic.youtube_data import YouTubeDataSession


class _Response:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_library_playlists_are_paginated_and_mapped_to_existing_provider_shape():
    calls = []

    class Session:
        def get(self, url, *, params, headers, timeout):
            calls.append((url, params, headers, timeout))
            if "pageToken" not in params:
                return _Response(
                    {
                        "items": [
                            {
                                "id": "PL_ONE",
                                "snippet": {"title": "Ruta larga"},
                                "contentDetails": {"itemCount": 51},
                            }
                        ],
                        "nextPageToken": "next-page",
                    }
                )
            return _Response(
                {
                    "items": [
                        {
                            "id": "PL_TWO",
                            "snippet": {"title": "Nocturna"},
                            "contentDetails": {"itemCount": 8},
                        }
                    ]
                }
            )

    yt = YouTubeDataSession("access-token", session=Session())

    assert yt.get_library_playlists(limit=None) == [
        {"playlistId": "PL_ONE", "title": "Ruta larga", "count": 51},
        {"playlistId": "PL_TWO", "title": "Nocturna", "count": 8},
    ]
    assert calls[0][1]["mine"] == "true"
    assert calls[1][1]["pageToken"] == "next-page"
    assert calls[0][2] == {"Authorization": "Bearer access-token"}


def test_liked_songs_expose_music_matching_fields_and_iso_duration():
    class Session:
        def get(self, url, *, params, headers, timeout):
            assert url.endswith("/videos")
            assert params["myRating"] == "like"
            return _Response(
                {
                    "pageInfo": {"totalResults": 287},
                    "items": [
                        {
                            "id": "video-1",
                            "snippet": {
                                "title": "Cruel Summer",
                                "channelTitle": "Taylor Swift - Topic",
                            },
                            "contentDetails": {"duration": "PT2M58S"},
                        }
                    ]
                }
            )

    liked = YouTubeDataSession("token", session=Session()).get_liked_songs(limit=1)

    assert liked == {
        "trackCount": 287,
        "tracks": [
            {
                "videoId": "video-1",
                "title": "Cruel Summer",
                "artists": [{"name": "Taylor Swift"}],
                "album": None,
                "duration_seconds": 178,
            }
        ],
    }


def test_playlist_items_are_hydrated_with_video_duration_and_artist():
    calls = []

    class Session:
        def get(self, url, *, params, headers, timeout):
            resource = url.rsplit("/", 1)[-1]
            calls.append((resource, params))
            if resource == "playlists":
                return _Response(
                    {
                        "items": [
                            {
                                "id": "PL_MIX",
                                "snippet": {"title": "Favoritas"},
                                "contentDetails": {"itemCount": 1},
                            }
                        ]
                    }
                )
            if resource == "playlistItems":
                return _Response(
                    {
                        "items": [
                            {
                                "contentDetails": {"videoId": "video-7"},
                                "snippet": {
                                    "title": "Fallback title",
                                    "videoOwnerChannelTitle": "Fallback artist",
                                },
                            }
                        ]
                    }
                )
            assert resource == "videos"
            assert params["id"] == "video-7"
            return _Response(
                {
                    "items": [
                        {
                            "id": "video-7",
                            "snippet": {
                                "title": "Night Drive",
                                "channelTitle": "Chromatics - Topic",
                            },
                            "contentDetails": {"duration": "PT4M42S"},
                        }
                    ]
                }
            )

    playlist = YouTubeDataSession("token", session=Session()).get_playlist(
        "PL_MIX", limit=None
    )

    assert playlist["title"] == "Favoritas"
    assert playlist["trackCount"] == 1
    assert playlist["tracks"] == [
        {
            "videoId": "video-7",
            "title": "Night Drive",
            "artists": [{"name": "Chromatics"}],
            "album": None,
            "duration_seconds": 282,
        }
    ]
    assert [resource for resource, _params in calls] == [
        "playlists",
        "playlistItems",
        "videos",
    ]
