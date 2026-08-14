"""Contract shapes for the typed dicts in ``domain.models``.

The TypedDicts are structural — a dict is a dict at runtime — so these
tests pin the key names the services, CLI and export writers rely on.
A rename here (or in the models) fails loudly instead of drifting.
"""

from __future__ import annotations

from spotify_to_tidal.domain.models import (
    FailedTrackDetail,
    PlaylistRef,
    SyncResult,
    TrackRecord,
)


def test_sync_result_core_triplet_keys():
    stats: SyncResult = {"total": 10, "matched": 7, "not_found": 3}
    assert stats["total"] == 10
    assert stats["matched"] + stats["not_found"] == stats["total"]


def test_sync_result_copy_extras():
    stats: SyncResult = {
        "total": 4,
        "matched": 4,
        "not_found": 0,
        "cancelled": False,
        "skipped": 2,
        "source_total": 6,
        "failed": [],
    }
    assert stats["cancelled"] is False
    assert stats["skipped"] + stats["total"] == stats["source_total"]


def test_sync_result_analyze_extras():
    stats: SyncResult = {
        "total": 5,
        "matched": 3,
        "not_found": 2,
        "tidal_unavailable": 1,
        "duration_seconds": 12.5,
        "by_strategy": {"album": 2, "track": 1},
        "telemetry_searched": 5,
        "tidal_governor": {"requests": 12},
    }
    assert stats["tidal_unavailable"] <= stats["not_found"]


def test_track_record_matched_shape():
    record: TrackRecord = {
        "yt_id": "abc123",
        "yt_title": "Song",
        "yt_artists": ["Artist"],
        "yt_url": "https://music.youtube.com/watch?v=abc123",
        "yt_duration": 180000,
        "tidal_id": 123456,
        "tidal_title": "Song",
        "tidal_artist": "Artist",
        "tidal_url": "https://tidal.com/track/123456",
        "score": 0.95,
    }
    assert record["tidal_id"] == 123456
    assert record["score"] > 0.0


def test_track_record_not_found_shape():
    record: TrackRecord = {
        "yt_id": "xyz789",
        "yt_title": "Missing",
        "yt_artists": ["Nobody"],
        "yt_url": "https://music.youtube.com/watch?v=xyz789",
        "yt_duration": 90000,
        "reason": "no-candidates",
    }
    assert record["reason"] == "no-candidates"
    assert "tidal_id" not in record


def test_track_record_legacy_aliases():
    record: TrackRecord = {
        "source_id": "t1",
        "source_artists": ["A"],
        "source_title": "T",
    }
    assert record["source_title"] == "T"


def test_failed_track_detail_shape():
    detail: FailedTrackDetail = {"id": 42, "name": "Track", "artist": "Artist"}
    assert detail["id"] == 42


def test_playlist_ref_is_a_pair():
    pair: PlaylistRef = ({"id": "sp1", "name": "P"}, None)
    spotify_playlist, tidal_playlist = pair
    assert spotify_playlist["id"] == "sp1"
    assert tidal_playlist is None
