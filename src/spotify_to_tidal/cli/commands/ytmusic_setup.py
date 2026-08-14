"""``--ytmusic-setup`` and ``--ytmusic-oauth`` commands."""

from __future__ import annotations

import getpass
import os
import sys

import yaml

from ...config import AppConfig, save_config
from ...infrastructure.session_paths import chmod_private

__all__ = ["run_browser_setup", "run_oauth"]

_PLACEHOLDER_CREDS = {"your_client_id", "your_client_secret"}


def _creds_usable(client_id: object, client_secret: object) -> bool:
    """True only for non-empty, non-placeholder string credentials (YAML can
    yield booleans/numbers; treat those as unusable instead of crashing)."""
    cid = client_id.strip() if isinstance(client_id, str) else ""
    csec = client_secret.strip() if isinstance(client_secret, str) else ""
    return bool(
        cid and csec and cid not in _PLACEHOLDER_CREDS and csec not in _PLACEHOLDER_CREDS
    )


def run_browser_setup(ctx) -> None:
    import ytmusicapi

    headers_file = ctx.ytmusic_headers
    # G3 fix: tras el write-back de OAuth, config.yml apunta a oauth.json;
    # re-ejecutar este comando no debe pisar el token OAuth con headers JSON.
    if "oauth.json" in os.path.basename(headers_file).lower():
        sys.exit(
            f"{headers_file} looks like an OAuth token file. Refusing to overwrite "
            "it with browser headers; run --ytmusic-setup with --ytmusic-headers "
            "pointing to a non-OAuth filename (e.g. .ytmusic_headers2.json)."
        )
    ytmusicapi.setup(filepath=headers_file)
    print(
        f"YouTube Music headers saved to {headers_file}. "
        "You can now run any --ytmusic-* command.",
        file=sys.stderr,
    )


def run_oauth(ctx) -> None:
    """Run the YouTube Music OAuth flow, persist the token to oauth.json, and
    write the ytmusic config block (headers_file/client_id/client_secret) back
    to config.yml so the next sync works without manual edits."""
    import ytmusicapi

    client_id = ctx.ytmusic_client_id
    client_secret = ctx.ytmusic_client_secret
    if not _creds_usable(client_id, client_secret):
        # G2/CLI-2: sin credenciales utilizables y sin TTY (spawn de la UI/CI)
        # -> fallo rápido; nunca bloquear en input()/getpass() sobre un pipe
        # abierto. Los placeholders de example_config.yml cuentan como faltantes.
        if not getattr(sys.stdin, "isatty", lambda: False)():
            sys.exit(
                "YouTube Music OAuth needs client_id/client_secret in config.yml "
                "(ytmusic section). No interactive prompt available."
            )
        print(
            "To setup OAuth, you must provide your Google Cloud Client ID "
            "and Client Secret.",
            file=sys.stderr,
        )
        client_id = input("Enter Client ID: ").strip()
        client_secret = getpass.getpass("Enter Client Secret: ").strip()
    if not _creds_usable(client_id, client_secret):
        sys.exit(
            "Client ID and Client Secret must be non-empty and not the "
            "example_config.yml placeholders."
        )

    print("\nStarting YouTube Music OAuth setup flow...", file=sys.stderr)
    try:
        ytmusicapi.setup_oauth(
            client_id=client_id,
            client_secret=client_secret,
            filepath="oauth.json",
            open_browser=True,
        )
    except Exception as e:
        sys.exit(f"OAuth setup failed: {e}")
    chmod_private("oauth.json")

    # G3/CLI-4: persistir el bloque ytmusic para que el próximo sync resuelva
    # oauth.json + credenciales sin editar config.yml a mano. Re-leemos el
    # archivo AHORA (no el snapshot del arranque): si se arregló o editó durante
    # el flujo del browser, esas ediciones no se pierden. Nunca reescribir un
    # archivo existente que no se pueda parsear como dict de YAML.
    config_path = ctx.args.config
    fresh = ctx.config
    if config_path and os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                parsed = yaml.safe_load(f)
        except (OSError, yaml.YAMLError, UnicodeDecodeError):
            sys.exit(
                f"OAuth succeeded (oauth.json saved), but {config_path} could "
                "not be read or is not valid YAML; fix it manually and re-run "
                "--ytmusic-oauth to persist the ytmusic block."
            )
        if not isinstance(parsed, dict):
            # Un archivo vacío o solo-comentarios (None) es un config válido
            # vacío para load_config; solo los no-mappings reales bloquean.
            if parsed is not None:
                sys.exit(
                    f"OAuth succeeded (oauth.json saved), but {config_path} is not "
                    "a YAML mapping; fix it manually and re-run --ytmusic-oauth to "
                    "persist the ytmusic block."
                )
            parsed = {}
        fresh = AppConfig(parsed)
    try:
        fresh.set_ytmusic(
            headers_file="oauth.json",
            client_id=client_id,
            client_secret=client_secret,
        )
        save_config(fresh, config_path)
    except Exception as e:
        sys.exit(
            f"OAuth succeeded (oauth.json saved), but {config_path} could not "
            f"be updated: {e}. Update the ytmusic block manually (headers_file: "
            "oauth.json, client_id, client_secret)."
        )

    print("\nOAuth setup complete! Saved to oauth.json.", file=sys.stderr)
    print(f"{config_path} was updated automatically (ytmusic block).", file=sys.stderr)
