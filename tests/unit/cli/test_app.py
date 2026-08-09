"""Tests for the CLI dispatcher + helpers."""

import pytest

from spotify_to_tidal.cli.app import _build_parser, _reconfigure_streams, main
from spotify_to_tidal.cli.commands.ytmusic_sync import _resolve_playlist_id
from spotify_to_tidal.cli.formatters import format_analyze_stats, format_sync_stats


def test_parser_has_core_flags():
    parser = _build_parser()
    args = parser.parse_args(["--ytmusic-list"])
    assert args.ytmusic_list is True
    assert args.config == "config.yml"


def test_parser_uri_flag():
    parser = _build_parser()
    args = parser.parse_args(["--uri", "abc"])
    assert args.uri == "abc"


def test_resolve_playlist_id_liked():
    args = type("A", (), {"ytmusic_liked": True, "ytmusic_analyze": None, "ytmusic_sync": None})()
    assert _resolve_playlist_id(args) == "LM"


def test_resolve_playlist_id_from_url():
    args = type(
        "A", (),
        {
            "ytmusic_liked": False,
            "ytmusic_analyze": "https://music.youtube.com/playlist?list=PL123&more",
            "ytmusic_sync": None,
        },
    )()
    assert _resolve_playlist_id(args) == "PL123"


def test_resolve_playlist_id_bare():
    args = type(
        "A", (),
        {
            "ytmusic_liked": False,
            "ytmusic_analyze": None,
            "ytmusic_sync": "PLxyz",
        },
    )()
    assert _resolve_playlist_id(args) == "PLxyz"


def test_resolve_playlist_id_missing_exits():
    args = type(
        "A", (),
        {"ytmusic_liked": False, "ytmusic_analyze": None, "ytmusic_sync": None},
    )()
    with pytest.raises(SystemExit):
        _resolve_playlist_id(args)


def test_format_analyze_stats_empty():
    assert format_analyze_stats({"total": 0}) == "Playlist is empty."


def test_format_analyze_stats_with_data():
    out = format_analyze_stats(
        {"total": 10, "matched": 7, "not_found": 3, "duration_seconds": 5.0}
    )
    assert "7 matched" in out
    assert "3 not found" in out
    assert "70.0%" in out


def test_format_sync_stats_with_data():
    out = format_sync_stats("My PL", {"total": 10, "matched": 8})
    assert "My PL" in out
    assert "8/10" in out
    assert "80.0%" in out


def test_format_sync_stats_empty():
    out = format_sync_stats("My PL", {"total": 0})
    assert "Created empty Tidal playlist 'My PL'." == out


def test_reconfigure_streams_noop_when_not_available():
    # Just make sure it doesn't crash even when the method is unavailable.
    _reconfigure_streams()


# --- tidal-copy flags + dispatcher (T-03) -----------------------------------
def test_parser_tidal_copy_flags():
    parser = _build_parser()
    args = parser.parse_args(
        [
            "--tidal-copy-playlist", "Favorites",
            "--tidal-copy-target-name", "Chill2",
            "--tidal-copy-source-file", "s.yml",
            "--tidal-copy-target-file", "t.yml",
        ]
    )
    assert args.tidal_copy_playlist == "Favorites"
    assert args.tidal_copy_target_name == "Chill2"
    assert args.tidal_copy_source_file == "s.yml"
    assert args.tidal_copy_target_file == "t.yml"


def test_parser_tidal_copy_defaults():
    args = _build_parser().parse_args(["--tidal-copy-playlist", "Favorites"])
    assert args.tidal_copy_target_name is None
    assert args.tidal_copy_source_file == ".session_source.yml"
    assert args.tidal_copy_target_file == ".session_target.yml"


def test_parser_tidal_copy_target_name_alone_is_noop():
    # Flat additive parser (D1): optional copy flags without the main flag
    # parse cleanly and dispatch nothing.
    args = _build_parser().parse_args(["--tidal-copy-target-name", "Chill2"])
    assert args.tidal_copy_playlist is None
    assert args.tidal_copy_target_name == "Chill2"


def test_dispatcher_routes_tidal_copy(mocker):
    mocker.patch("spotify_to_tidal.cli.app.load_config", return_value=mocker.MagicMock())
    mock_cmd = mocker.patch(
        "spotify_to_tidal.cli.commands.tidal_copy.run_tidal_copy"
    )
    mocker.patch(
        "sys.argv",
        ["spotify_to_tidal", "--tidal-copy-playlist", "Favorites"],
    )
    main()
    mock_cmd.assert_called_once()
    routed = mock_cmd.call_args.args[0].args
    assert routed.tidal_copy_playlist == "Favorites"
    assert routed.tidal_copy_target_name is None
