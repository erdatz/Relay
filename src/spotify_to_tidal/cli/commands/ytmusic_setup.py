"""``--ytmusic-setup`` and ``--ytmusic-oauth`` commands."""

from __future__ import annotations

import getpass
import sys

from spotify_to_tidal.infrastructure.session_paths import chmod_private

__all__ = ["run_browser_setup", "run_oauth"]


def run_browser_setup(ctx) -> None:
    import ytmusicapi

    headers_file = ctx.ytmusic_headers
    ytmusicapi.setup(filepath=headers_file)
    print(
        f"YouTube Music headers saved to {headers_file}. "
        "You can now run any --ytmusic-* command."
    )


def run_oauth(ctx) -> None:
    """Run the YouTube Music OAuth flow and persist the token to oauth.json."""
    import ytmusicapi

    client_id = ctx.ytmusic_client_id
    client_secret = ctx.ytmusic_client_secret
    if not client_id or not client_secret:
        print(
            "To setup OAuth, you must provide your Google Cloud Client ID "
            "and Client Secret."
        )
        client_id = input("Enter Client ID: ").strip()
        client_secret = getpass.getpass("Enter Client Secret: ").strip()
    if not client_id or not client_secret:
        sys.exit("Client ID and Client Secret cannot be empty.")

    print("\nStarting YouTube Music OAuth setup flow...")
    try:
        ytmusicapi.setup_oauth(
            client_id=client_id,
            client_secret=client_secret,
            filepath="oauth.json",
            open_browser=True,
        )
        chmod_private("oauth.json")
    except Exception as e:
        sys.exit(f"OAuth setup failed: {e}")

    print("\nOAuth setup complete! Saved to oauth.json.")
    print("You should now update config.yml under 'ytmusic' with:")
    print("  headers_file: oauth.json")
    print("  client_id: <your Google Cloud client id>")
    print("  client_secret: <your Google Cloud client secret>")
