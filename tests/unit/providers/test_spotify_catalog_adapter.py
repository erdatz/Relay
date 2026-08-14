"""Contract tests for the Spotify catalog adapter."""

import asyncio

import pytest
import requests
from spotipy.exceptions import SpotifyException, SpotifyOauthError

from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
    TrackIdentity,
)
from spotify_to_tidal.providers.spotify.catalog import SpotifyCatalogAdapter


def _source(**overrides) -> TrackIdentity:
    values = {
        "provider": "tidal",
        "native_id": "td-source",
        "title": "Blue Train",
        "artists": ("John Coltrane",),
        "duration_ms": 640_000,
        "isrc": "US-BN1-57-00001",
    }
    values.update(overrides)
    return TrackIdentity(**values)


def test_title_artist_search_returns_canonical_tracks_within_budget(mocker):
    spotify = mocker.Mock()
    spotify.search.return_value = {
        "tracks": {
            "items": [
                {
                    "id": "sp-1",
                    "name": "Blue Train",
                    "artists": [
                        {"name": "John Coltrane"},
                        {"name": "Lee Morgan"},
                    ],
                    "duration_ms": 640_123,
                    "external_ids": {"isrc": "USBN15700001"},
                    "version": "Remastered",
                    "track_number": 1,
                    "album": {
                        "name": "Blue Train",
                        "release_date": "1957-09-15",
                    },
                },
                {"id": "sp-2", "name": "Ignored by budget"},
            ]
        }
    }
    adapter = SpotifyCatalogAdapter(spotify)

    result = asyncio.run(adapter.search(SearchIntent("title_artist", _source(), budget=1)))

    assert adapter.provider == "spotify"
    assert adapter.capabilities.supports_isrc_search is True
    assert result == [
        CatalogTrack(
            provider="spotify",
            native_id="sp-1",
            title="Blue Train",
            artists=("John Coltrane", "Lee Morgan"),
            duration_ms=640_123,
            isrc="USBN15700001",
            version="Remastered",
            album="Blue Train",
            track_number=1,
            year=1957,
            metadata_quality="high",
        )
    ]
    spotify.search.assert_called_once_with(
        q='track:"Blue Train" artist:"John Coltrane"',
        type="track",
        limit=1,
    )


@pytest.mark.parametrize(
    "sdk_error",
    [
        requests.ConnectionError("offline"),
        SpotifyOauthError("expired token"),
        SpotifyException(429, -1, "slow down"),
    ],
)
def test_sdk_unavailability_is_not_reported_as_an_empty_catalog(mocker, sdk_error):
    spotify = mocker.Mock()
    spotify.search.side_effect = sdk_error
    adapter = SpotifyCatalogAdapter(spotify)

    with pytest.raises(CatalogUnavailableError, match="Spotify catalog unavailable"):
        asyncio.run(adapter.search(SearchIntent("title", _source(), budget=3)))


def test_isrc_miss_is_a_genuine_empty_result(mocker):
    spotify = mocker.Mock()
    spotify.search.return_value = {"tracks": {"items": []}}
    adapter = SpotifyCatalogAdapter(spotify)

    result = asyncio.run(adapter.search(SearchIntent("isrc", _source(), budget=4)))

    assert result == []
    spotify.search.assert_called_once_with(
        q="isrc:US-BN1-57-00001",
        type="track",
        limit=4,
    )


def test_results_without_native_id_are_ignored(mocker):
    spotify = mocker.Mock()
    spotify.search.return_value = {
        "tracks": {
            "items": [
                {"name": "Missing id"},
                {"id": "sp-valid", "name": "Blue Train"},
            ]
        }
    }
    adapter = SpotifyCatalogAdapter(spotify)

    result = asyncio.run(adapter.search(SearchIntent("title", _source(), budget=2)))

    assert [track.native_id for track in result] == ["sp-valid"]


def test_zero_budget_skips_the_sdk_boundary(mocker):
    spotify = mocker.Mock()
    adapter = SpotifyCatalogAdapter(spotify)

    assert asyncio.run(adapter.search(SearchIntent("title", _source(), budget=0))) == []
    spotify.search.assert_not_called()
