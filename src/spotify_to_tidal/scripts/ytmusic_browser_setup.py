"""Non-interactive YouTube Music browser-headers setup (Electron UI backend).

Converts a raw browser request-headers block (copied from the YouTube Music
network tab) into a ytmusicapi headers JSON file, verifies the session against
YouTube Music, and persists the ``ytmusic.headers_file`` pointer in config.yml.

The Electron app spawns this script with piped stdio, so it never prompts
(no ``input()``/``getpass()`` anywhere) and follows a strict output contract:

* success: the first stdout line is exactly ``AUTH_OK ytmusic`` followed by a
  short friendly line; exit code 0.
* failure: a clear message on stderr; exit code 1.

Run with ``python -m spotify_to_tidal.scripts.ytmusic_browser_setup`` after
installing the package.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

from ..config import DEFAULT_CONFIG_PATH, load_config, save_config

__all__ = ["main", "run_setup", "ytmusic_user_error"]

DEFAULT_HEADERS_FILE = ".ytmusic_headers.json"


def ytmusic_user_error():
    """Return the ``YTMusicUserError`` class of the installed ytmusicapi.

    ytmusicapi >= 1.10 defines it in ``ytmusicapi.exceptions`` and no longer
    re-exports it at the package top level, while older releases exposed it as
    ``ytmusicapi.YTMusicUserError``. Resolving it here keeps the script working
    across versions.
    """
    import ytmusicapi

    exc = getattr(ytmusicapi, "YTMusicUserError", None)
    if exc is None:
        from ytmusicapi.exceptions import YTMusicUserError

        exc = YTMusicUserError
    return exc


def _persist_config_pointer(config_path: str, headers_out_basename: str) -> int:
    """Point config.yml's ``ytmusic.headers_file`` at the new file when needed.

    Only writes when the resolved pointer differs from the saved file's
    basename (so an OAuth flow pointing at oauth.json is not disturbed when the
    browser flow writes the default file). Never rewrites an existing config
    that cannot be parsed as a YAML mapping (same guard as ``run_oauth`` in
    ``cli/commands/ytmusic_setup.py``); the headers file is already saved at
    that point, so the error message says so.

    Returns 0 when there was nothing to do or the write succeeded, 1 after
    printing a clear error to stderr.
    """
    try:
        config = load_config(config_path)
    except ValueError as e:
        # Config rota (fail-fast de load_config): el headers file ya está
        # guardado en ese punto, así que el mensaje lo dice y devuelve 1.
        print(
            f"ERROR: headers saved to {headers_out_basename}, but {e}; "
            "fix it manually and re-run the setup to persist the ytmusic "
            "block.",
            file=sys.stderr,
        )
        return 1
    if config.ytmusic_headers_file() == headers_out_basename:
        return 0

    if Path(config_path).exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                parsed = yaml.safe_load(f)
        except (OSError, yaml.YAMLError, UnicodeDecodeError) as e:
            print(
                f"ERROR: headers saved to {headers_out_basename}, but "
                f"{config_path} could not be read or is not valid YAML ({e}); "
                "fix it manually and re-run the setup to persist the ytmusic "
                "block.",
                file=sys.stderr,
            )
            return 1
        if parsed is not None and not isinstance(parsed, dict):
            # An empty or comments-only file (None) is a valid empty config for
            # load_config; only real non-mappings block the write-back.
            print(
                f"ERROR: headers saved to {headers_out_basename}, but "
                f"{config_path} is not a YAML mapping; fix it manually and "
                "re-run the setup to persist the ytmusic block.",
                file=sys.stderr,
            )
            return 1

    try:
        # set_ytmusic only applies non-None kwargs, so any existing
        # client_id/client_secret in the ytmusic block are preserved.
        config.set_ytmusic(headers_file=headers_out_basename)
        save_config(config, config_path)
    except Exception as e:  # noqa: BLE001
        print(
            f"ERROR: headers saved to {headers_out_basename}, but {config_path} "
            f"could not be updated: {e}. Update the ytmusic block manually "
            f"(headers_file: {headers_out_basename}).",
            file=sys.stderr,
        )
        return 1
    return 0


def run_setup(headers_in: str, headers_out: str, config_path: str) -> int:
    """Run the browser-headers setup; returns the process exit code.

    Steps: read the raw headers text file, let ``ytmusicapi.setup`` validate and
    write the JSON headers file, verify the session with a real API call, then
    persist the config pointer if it changed.
    """
    import ytmusicapi  # lazy import, same pattern as cli/commands/ytmusic_setup.py

    YTMusicUserError = ytmusic_user_error()

    headers_out_basename = Path(headers_out).name
    # Same guard as run_browser_setup (G3 fix): open_ytmusic_session treats
    # filenames containing "oauth.json" as the OAuth flow, so browser headers
    # must never be written over the OAuth token file.
    if "oauth.json" in headers_out_basename.lower():
        print(
            f"ERROR: {headers_out} looks like an OAuth token file. Refusing to "
            "overwrite it with browser headers; use --headers-out with a "
            f"different name (e.g. {DEFAULT_HEADERS_FILE}).",
            file=sys.stderr,
        )
        return 1

    headers_in_path = Path(headers_in)
    if not headers_in_path.is_file():
        print(
            f"ERROR: headers file not found: {headers_in}. Copy the request "
            "headers from the YouTube Music network tab into a text file and "
            "pass it with --headers-in.",
            file=sys.stderr,
        )
        return 1
    try:
        text = headers_in_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        print(f"ERROR: could not read {headers_in}: {e}", file=sys.stderr)
        return 1

    if text.lstrip().startswith("{"):
        print(
            "WARNING: the pasted text looks like a JSON blob; passing it "
            "through as-is (ytmusicapi accepts both formats).",
            file=sys.stderr,
        )

    try:
        # Writes the JSON headers file and validates that cookie and
        # x-goog-authuser are present (YTMusicUserError otherwise).
        ytmusicapi.setup(filepath=headers_out, headers_raw=text)
    except YTMusicUserError as e:
        print(
            f"ERROR: invalid headers: {e} Make sure you are logged in to "
            "YouTube Music, then re-copy the request headers from the network "
            "tab.",
            file=sys.stderr,
        )
        return 1
    except Exception as e:  # noqa: BLE001
        print(
            f"ERROR: could not save the headers file {headers_out}: {e}",
            file=sys.stderr,
        )
        return 1

    try:
        client = ytmusicapi.YTMusic(headers_out)
        logged_in = _session_is_logged_in(client)
        result = client.get_library_playlists(limit=1)
    except YTMusicUserError as e:
        print(
            f"ERROR: not logged in / bad session: {e} Re-copy the request "
            "headers while logged in to YouTube Music and try again.",
            file=sys.stderr,
        )
        return 1
    except Exception as e:  # noqa: BLE001
        print(
            f"ERROR: could not verify the session with YouTube Music: {e} "
            f"(check your connection). The headers were saved to {headers_out}; "
            "re-run the setup once your connection is back.",
            file=sys.stderr,
        )
        return 1

    if logged_in is False:
        print(
            "ERROR: this cookie is not from a logged in YouTube Music session. "
            "Log in to YouTube Music in your browser, then re-copy the cookie "
            "from a request to music.youtube.com/youtubei.",
            file=sys.stderr,
        )
        return 1

    if isinstance(result, dict) and "error" in result:
        print(
            f"ERROR: YouTube Music rejected the session: {result['error']} "
            "Re-copy the request headers while logged in to YouTube Music.",
            file=sys.stderr,
        )
        return 1

    code = _persist_config_pointer(config_path, headers_out_basename)
    if code != 0:
        return code

    # Output contract for the Electron UI: first line exactly AUTH_OK ytmusic.
    print("AUTH_OK ytmusic")
    print(
        f"YouTube Music headers saved to {headers_out} and verified. "
        "You can now sync your playlists.",
        file=sys.stderr,
    )
    return 0


def _session_is_logged_in(client) -> bool | None:
    """Detect whether the ytmusicapi client holds a logged-in session.

    YouTube Music answers with HTTP 200 even for logged-out sessions (the
    body then carries ``logged_in: "0"`` in the response tracking params),
    so ``get_library_playlists`` returning ``[]`` is not proof of a valid
    session. This reads the ``logged_in`` marker from a lightweight browse
    call; returns None when the marker is absent (API changed), in which
    case the caller falls back to the legacy list-based check.
    """
    response = client._send_request("browse", {"browseId": "FEmusic_liked_playlists"})
    if not isinstance(response, dict):
        return None
    for group in response.get("responseContext", {}).get("serviceTrackingParams", []):
        for param in group.get("params", []):
            if param.get("key") == "logged_in":
                return param.get("value") == "1"
    return None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="spotify_to_tidal_ytmusic_browser_setup",
        description=(
            "Convert raw browser request headers into a ytmusicapi headers JSON "
            "file, verify the YouTube Music session and persist the "
            "ytmusic.headers_file pointer in config.yml (non-interactive; used "
            "by the desktop app)."
        ),
    )
    parser.add_argument(
        "--headers-in",
        required=True,
        help="path to a text file with the raw browser request headers",
    )
    parser.add_argument(
        "--headers-out",
        default=DEFAULT_HEADERS_FILE,
        help=(
            "path where the ytmusicapi headers JSON is written "
            f"(default: {DEFAULT_HEADERS_FILE})"
        ),
    )
    parser.add_argument(
        "--config",
        default=DEFAULT_CONFIG_PATH,
        help=(
            "path to config.yml (default: " + DEFAULT_CONFIG_PATH
            + ", resolved from the current directory)"
        ),
    )
    args = parser.parse_args(argv)
    raise SystemExit(run_setup(args.headers_in, args.headers_out, args.config))


if __name__ == "__main__":
    main()
