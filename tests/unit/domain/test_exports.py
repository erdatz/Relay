"""Tests for :mod:`spotify_to_tidal.domain.exports` and dataclass adapters."""

import csv
from pathlib import Path

from spotify_to_tidal.domain.exports import (
    write_match_csv,
    write_not_found_txt,
    write_simple_not_found_log,
)


def _matched_sample():
    return [
        {
            "yt_id": "yt1",
            "yt_title": "Track 1",
            "yt_artists": ["A", "B"],
            "yt_url": "https://music.youtube.com/watch?v=yt1",
            "yt_duration": 180_000,
            "tidal_id": 12345,
            "tidal_title": "Track 1",
            "tidal_artist": "A",
            "tidal_url": "",
            "score": 9.5,
        }
    ]


def _not_found_sample():
    return [
        {
            "yt_id": "yt2",
            "yt_title": "Track 2",
            "yt_artists": ["C"],
            "yt_url": "https://music.youtube.com/watch?v=yt2",
            "yt_duration": 200_000,
            "reason": "low-score",
        }
    ]


def test_write_match_csv(tmp_path: Path):
    path = write_match_csv(
        _matched_sample(), _not_found_sample(), "My Playlist", str(tmp_path)
    )
    p = Path(path)
    assert p.exists()
    assert p.parent == tmp_path

    with p.open("r", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 2
    assert rows[0]["status"] == "matched"
    assert rows[0]["tidal_id"] == "12345"
    assert rows[1]["status"] == "not_found"
    assert rows[1]["reason"] == "low-score"


def test_write_not_found_txt(tmp_path: Path):
    path = write_not_found_txt(_not_found_sample(), "My Playlist", str(tmp_path))
    p = Path(path)
    assert p.exists()
    content = p.read_text(encoding="utf-8")
    assert "Playlist: My Playlist" in content
    assert "yt2: C - Track 2" in content


def test_write_simple_not_found_log_appends(tmp_path: Path):
    log_file = tmp_path / "songs_not_found.txt"

    write_simple_not_found_log(
        ["aa: Artist - Title"], "Playlist A", file_path=log_file
    )
    write_simple_not_found_log(
        ["bb: Artist2 - Title2"], "Playlist B", file_path=log_file
    )

    content = log_file.read_text(encoding="utf-8")
    assert "Playlist A" in content
    assert "Playlist B" in content
    assert "aa: Artist - Title" in content
    assert "bb: Artist2 - Title2" in content

