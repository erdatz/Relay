"""Contract tests for the Tidal catalog adapter."""

import asyncio
from datetime import date
from types import SimpleNamespace

import pytest
import requests
import tidalapi
from tidalapi.exceptions import (
    AuthenticationError,
    InvalidISRC,
    ObjectNotFound,
    TooManyRequests,
)

from spotify_to_tidal.domain.matching.v2 import (
    CatalogTrack,
    CatalogUnavailableError,
    SearchIntent,
    TrackIdentity,
    TrackMatchingEngine,
)
from spotify_to_tidal.domain.matching import MatchTelemetryCollector
from spotify_to_tidal.providers.tidal.catalog import TidalCatalogAdapter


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


def _track(track_id="td-1", *, duration=640):
    return SimpleNamespace(
        id=track_id,
        name="Blue Train",
        artists=[SimpleNamespace(name="John Coltrane")],
        duration=duration,
        isrc="USBN15700001",
        version="Remastered",
        track_num=1,
        album=SimpleNamespace(name="Blue Train", release_date=date(1957, 9, 15)),
    )


def test_isrc_search_uses_tidal_capability_and_returns_canonical_tracks(mocker):
    tidal = mocker.Mock()
    tidal.get_tracks_by_isrc.return_value = [_track()]
    adapter = TidalCatalogAdapter(tidal)

    result = asyncio.run(adapter.search(SearchIntent("isrc", _source(), budget=1)))

    assert adapter.provider == "tidal"
    assert adapter.capabilities.supports_isrc_search is True
    assert result == [
        CatalogTrack(
            provider="tidal",
            native_id="td-1",
            title="Blue Train",
            artists=("John Coltrane",),
            duration_ms=640_000,
            isrc="USBN15700001",
            version="Remastered",
            album="Blue Train",
            track_number=1,
            year=1957,
            metadata_quality="high",
        )
    ]
    tidal.get_tracks_by_isrc.assert_called_once_with("USBN15700001")


def test_decimal_duration_preserves_milliseconds(mocker):
    tidal = mocker.Mock()
    tidal.get_tracks_by_isrc.return_value = [_track(duration=180.75)]
    adapter = TidalCatalogAdapter(tidal)

    result = asyncio.run(adapter.search(SearchIntent("isrc", _source(), budget=1)))

    assert result[0].duration_ms == 180_750


def test_title_artist_search_maps_exactly_one_sdk_invocation(mocker):
    tidal = mocker.Mock()
    first = _track("td-1")
    tidal.search.return_value = {"tracks": [first]}
    adapter = TidalCatalogAdapter(tidal)

    result = asyncio.run(
        adapter.search(SearchIntent("title_artist", _source(isrc=None), budget=2))
    )

    assert [track.native_id for track in result] == ["td-1"]
    assert tidal.search.call_args_list == [
        mocker.call(
            "Blue Train John Coltrane",
            models=[tidalapi.media.Track],
            limit=2,
        ),
    ]


def test_engine_can_stop_after_conclusive_structured_tidal_search():
    class Tidal:
        def __init__(self) -> None:
            self.calls = 0

        def search(self, *_args, **_kwargs):
            self.calls += 1
            if self.calls > 1:
                raise TooManyRequests(retry_after=12)
            track = _track()
            track.version = None
            return {"tracks": [track]}

    tidal = Tidal()
    decision = asyncio.run(
        TrackMatchingEngine({"tidal": TidalCatalogAdapter(tidal)}).find_match(
            _source(isrc=None), "tidal"
        )
    )

    assert decision.status == "matched"
    assert tidal.calls == 1


@pytest.mark.parametrize(
    "sdk_error",
    [
        requests.ConnectionError("offline"),
        AuthenticationError("expired session"),
        TooManyRequests(retry_after=12),
        InvalidISRC("HTTP failure collapsed by tidalapi"),
    ],
)
def test_sdk_unavailability_is_not_reported_as_an_empty_catalog(mocker, sdk_error):
    tidal = mocker.Mock()
    tidal.search.side_effect = sdk_error
    adapter = TidalCatalogAdapter(tidal)

    with pytest.raises(CatalogUnavailableError, match="Tidal catalog unavailable"):
        asyncio.run(adapter.search(SearchIntent("title", _source(), budget=3)))


def test_isrc_miss_is_a_genuine_empty_result(mocker):
    tidal = mocker.Mock()
    tidal.get_tracks_by_isrc.side_effect = ObjectNotFound("no matching ISRC")
    adapter = TidalCatalogAdapter(tidal)

    result = asyncio.run(adapter.search(SearchIntent("isrc", _source(), budget=4)))

    assert result == []


def test_isrc_results_without_native_id_are_ignored(mocker):
    tidal = mocker.Mock()
    tidal.get_tracks_by_isrc.return_value = [_track(None), _track("td-valid")]
    adapter = TidalCatalogAdapter(tidal)

    result = asyncio.run(adapter.search(SearchIntent("isrc", _source(), budget=2)))

    assert [track.native_id for track in result] == ["td-valid"]


def test_zero_budget_skips_the_sdk_boundary(mocker):
    tidal = mocker.Mock()
    adapter = TidalCatalogAdapter(tidal)

    assert asyncio.run(adapter.search(SearchIntent("title", _source(), budget=0))) == []
    tidal.search.assert_not_called()
    tidal.get_tracks_by_isrc.assert_not_called()


def test_isrc_metric_names_the_observable_sdk_call_not_hidden_transport_requests():
    class Response:
        def __init__(self, payload):
            self._payload = payload

        def json(self):
            return self._payload

    class TransportStub:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def request(self, _method, path, **_kwargs):
            self.calls.append(path)
            if path == "tracks":
                return Response({"data": [{"id": "td-1"}, {"id": "td-2"}]})
            return Response({"id": path.rsplit("/", 1)[-1]})

        def map_json(self, payload, *, parse):
            track = parse.__self__
            track.id = payload["id"]
            track.name = track.title = "Blue Train"
            track.artists = [SimpleNamespace(name="John Coltrane")]
            track.duration = 640
            track.isrc = "USBN15700001"
            track.version = None
            track.album = SimpleNamespace(name="Blue Train", release_date=None)
            track.track_num = 1
            return track

    session = tidalapi.Session()
    transport = TransportStub()
    session.request = transport
    telemetry = MatchTelemetryCollector()
    engine = TrackMatchingEngine(
        {"tidal": TidalCatalogAdapter(session)}, telemetry=telemetry
    )

    decision = asyncio.run(engine.find_match(_source(), "tidal"))

    observation = telemetry.snapshot().observations[0]
    assert decision.status == "exact"
    assert observation.sdk_calls == 1
    assert transport.calls == ["tracks", "tracks/td-1", "tracks/td-2"]
