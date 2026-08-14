"""Contract tests for the YouTube Music catalog adapter."""

import asyncio

import pytest
import requests
from ytmusicapi.exceptions import YTMusicServerError, YTMusicUserError

from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
    TrackIdentity,
)
from spotify_to_tidal.providers.ytmusic.catalog import YTMusicCatalogAdapter


def _source(**overrides) -> TrackIdentity:
    values = {
        "provider": "spotify",
        "native_id": "sp-source",
        "title": "Blue Train",
        "artists": ("John Coltrane",),
        "duration_ms": 640_000,
        "isrc": "USBN15700001",
    }
    values.update(overrides)
    return TrackIdentity(**values)


def test_song_search_discards_missing_video_ids_and_maps_canonical_metadata(mocker):
    ytmusic = mocker.Mock()
    ytmusic.search.return_value = [
        {"title": "Header without a playable id"},
        {
            "videoId": "yt-1",
            "title": "Blue Train",
            "artists": [
                {"name": "John Coltrane"},
                {"name": "Lee Morgan"},
            ],
            "duration_seconds": 640,
            "isrc": "USBN15700001",
            "version": "Remastered",
            "album": {"name": "Blue Train"},
            "year": "1957",
            "trackNumber": 1,
        },
    ]
    adapter = YTMusicCatalogAdapter(ytmusic)

    result = asyncio.run(
        adapter.search(SearchIntent("title_artist", _source(), budget=2))
    )

    assert adapter.provider == "ytmusic"
    assert adapter.capabilities.supports_isrc_search is False
    assert result == [
        CatalogTrack(
            provider="ytmusic",
            native_id="yt-1",
            title="Blue Train",
            artists=("John Coltrane", "Lee Morgan"),
            duration_ms=640_000,
            isrc="USBN15700001",
            version="Remastered",
            album="Blue Train",
            track_number=1,
            year=1957,
            metadata_quality="standard",
        )
    ]
    ytmusic.search.assert_called_once_with(
        "Blue Train John Coltrane",
        filter="songs",
        limit=2,
    )


@pytest.mark.parametrize(
    ("display_duration", "expected_ms"),
    [("3:00", 180_000), ("1:02:03", 3_723_000)],
)
def test_display_duration_is_used_when_duration_seconds_is_missing(
    mocker, display_duration, expected_ms
):
    ytmusic = mocker.Mock()
    ytmusic.search.return_value = [
        {
            "videoId": "yt-duration",
            "title": "Blue Train",
            "artists": [{"name": "John Coltrane"}],
            "duration": display_duration,
        }
    ]
    adapter = YTMusicCatalogAdapter(ytmusic)

    result = asyncio.run(adapter.search(SearchIntent("title", _source(), budget=1)))

    assert result[0].duration_ms == expected_ms


def test_none_results_are_ignored(mocker):
    ytmusic = mocker.Mock()
    ytmusic.search.return_value = [
        None,
        {
            "videoId": "yt-valid",
            "title": "Blue Train",
            "artists": [{"name": "John Coltrane"}],
        },
    ]
    adapter = YTMusicCatalogAdapter(ytmusic)

    result = asyncio.run(adapter.search(SearchIntent("title", _source(), budget=2)))

    assert [track.native_id for track in result] == ["yt-valid"]


@pytest.mark.parametrize(
    "sdk_error",
    [
        requests.ConnectionError("offline"),
        YTMusicUserError("authentication expired"),
        YTMusicServerError("Server returned HTTP 429"),
    ],
)
def test_sdk_unavailability_is_not_reported_as_an_empty_catalog(mocker, sdk_error):
    ytmusic = mocker.Mock()
    ytmusic.search.side_effect = sdk_error
    adapter = YTMusicCatalogAdapter(ytmusic)

    with pytest.raises(CatalogUnavailableError, match="YouTube Music catalog unavailable"):
        asyncio.run(adapter.search(SearchIntent("title", _source(), budget=3)))


def test_genuine_empty_song_search_returns_an_empty_list(mocker):
    ytmusic = mocker.Mock()
    ytmusic.search.return_value = []
    adapter = YTMusicCatalogAdapter(ytmusic)

    result = asyncio.run(adapter.search(SearchIntent("title", _source(), budget=4)))

    assert result == []


def test_zero_budget_skips_the_sdk_boundary(mocker):
    ytmusic = mocker.Mock()
    adapter = YTMusicCatalogAdapter(ytmusic)

    assert asyncio.run(adapter.search(SearchIntent("title", _source(), budget=0))) == []
    ytmusic.search.assert_not_called()
