"""Tests for the provider-agnostic track tokenisation (track_tokens.py).

The token ficha is the shared input of the generic matcher: every
service adapter (Tidal objects, Spotify dicts, YT Music dicts) collapses
onto the same frozen shape so one scorer can serve every new route.
"""

from types import SimpleNamespace

import pytest

from spotify_to_tidal.domain.matching.track_tokens import (
    TrackTokens,
    from_spotify,
    from_tidal,
    from_ytmusic,
)


class TestFromTidal:
    def test_extracts_name_artists_duration_isrc(self):
        track = SimpleNamespace(
            name="Song One",
            artists=[SimpleNamespace(name="Artist A"), SimpleNamespace(name="Artist B")],
            duration=217.0,
            isrc="USABC1234567",
        )
        tokens = from_tidal(track)
        assert tokens == TrackTokens(
            title="Song One",
            artists=("Artist A", "Artist B"),
            duration_ms=217000,
            isrc="USABC1234567",
            source_id=None,
        )

    def test_duration_seconds_to_ms(self):
        tokens = from_tidal(
            SimpleNamespace(name="X", artists=[], duration=90.5, isrc=None)
        )
        assert tokens.duration_ms == 90500

    def test_missing_duration_and_isrc_are_zeroed(self):
        tokens = from_tidal(SimpleNamespace(name="X", artists=[], duration=None, isrc=None))
        assert tokens.duration_ms == 0
        assert tokens.isrc is None

    def test_missing_artists_are_skipped(self):
        track = SimpleNamespace(
            name="X", artists=[SimpleNamespace(name="A"), SimpleNamespace(name="")], duration=0, isrc=None
        )
        assert from_tidal(track).artists == ("A",)


class TestFromSpotify:
    def test_extracts_dict_track(self):
        track = {
            "id": "11dFghVXANMlKmJXsNCbNl",
            "name": "Song One",
            "artists": [{"name": "Artist A"}, {"name": "Artist B"}],
            "duration_ms": 217000,
            "external_ids": {"isrc": "USABC1234567"},
        }
        tokens = from_spotify(track)
        assert tokens == TrackTokens(
            title="Song One",
            artists=("Artist A", "Artist B"),
            duration_ms=217000,
            isrc="USABC1234567",
            source_id="11dFghVXANMlKmJXsNCbNl",
        )

    def test_missing_external_ids_means_no_isrc(self):
        tokens = from_spotify({"id": "1", "name": "X", "artists": [], "duration_ms": 0})
        assert tokens.isrc is None

    def test_empty_artist_names_are_dropped(self):
        tokens = from_spotify(
            {"id": "1", "name": "X", "artists": [{"name": ""}, {"name": "A"}], "duration_ms": 0}
        )
        assert tokens.artists == ("A",)


class TestFromYtmusic:
    def test_extracts_ytmusicapi_shape(self):
        track = {
            "videoId": "abc123",
            "title": "Song One",
            "artists": [{"name": "Artist A"}],
            "duration_seconds": 217,
        }
        tokens = from_ytmusic(track)
        assert tokens == TrackTokens(
            title="Song One",
            artists=("Artist A",),
            duration_ms=217000,
            isrc=None,
            source_id="abc123",
        )

    def test_accepts_youtube_data_adapter_shape(self):
        # youtube_data._track_from_video produces videoId/title/artists/duration_seconds.
        track = {
            "videoId": "vid1",
            "title": "Song One",
            "artists": [{"name": "Artist A - Topic"}],
            "duration_seconds": 180,
        }
        assert from_ytmusic(track).duration_ms == 180000

    def test_parses_colon_duration_string(self):
        track = {"videoId": "1", "title": "X", "artists": [], "duration": "4:32"}
        assert from_ytmusic(track).duration_ms == 272000

    def test_parses_hour_colon_duration_string(self):
        track = {"videoId": "1", "title": "X", "artists": [], "duration": "1:02:03"}
        assert from_ytmusic(track).duration_ms == 3723000

    def test_accepts_video_id_alias(self):
        track = {"video_id": "vid", "title": "X", "artists": [], "duration_seconds": 60}
        assert from_ytmusic(track).source_id == "vid"

    def test_missing_duration_is_zero(self):
        track = {"videoId": "1", "title": "X", "artists": []}
        assert from_ytmusic(track).duration_ms == 0

    def test_rejects_empty_title(self):
        with pytest.raises(ValueError):
            from_ytmusic({"videoId": "1", "title": "", "artists": []})
