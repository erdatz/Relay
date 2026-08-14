"""Plain-text export of not-found tracks.

The format is intentionally compatible with the legacy
``import_not_found_to_erdatz_favorites.py`` script: every line is

    <id>: <artists> - <title>

so the re-check tool can parse it back.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable

from ._filename import safe_filename, timestamp
from ..models import TrackRecord

__all__ = ["write_not_found_txt", "write_simple_not_found_log"]


def write_not_found_txt(
    not_found: Iterable[TrackRecord],
    playlist_name: str,
    output_dir: str,
) -> str:
    """Write the not-found list to ``<dir>/songs not found - <name> <ts>.txt``.

    Returns the absolute path of the written file.
    """
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"songs not found - {safe_filename(playlist_name)} {timestamp()}.txt"
    path = out_dir / fname
    with path.open("w", encoding="utf-8") as f:
        f.write("==========================\n")
        f.write(f"Playlist: {playlist_name}\n")
        f.write("==========================\n")
        for n in not_found:
            yt_id = n.get("yt_id", "") or n.get("source_id", "")
            artists = ", ".join(
                n.get("yt_artists", []) or n.get("source_artists", []) or []
            )
            title = n.get("yt_title", "") or n.get("source_title", "")
            f.write(f"{yt_id}: {artists} - {title}\n")
    return str(path)


def write_simple_not_found_log(
    not_found_lines: Iterable[str],
    playlist_name: str,
    file_path: str | Path = "songs not found.txt",
) -> str:
    """Append a section to the legacy ``songs not found.txt`` file.

    Used by the Spotify → Tidal flow which only has the
    ``<id>: <artists> - <title>`` string assembled at the call site.
    """
    path = Path(file_path)
    header = (
        "==========================\n"
        f"Playlist: {playlist_name}\n"
        "==========================\n"
    )
    with path.open("a", encoding="utf-8") as f:
        f.write(header)
        for line in not_found_lines:
            f.write(f"{line}\n")
    return str(path)
