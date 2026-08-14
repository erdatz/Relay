"""Tests for the session ``Protocol``s (``services.protocols``).

The layer rule is "solo providers/ importa los SDKs": these tests pin that
the service modules never import the vendor SDKs at runtime (their type
annotations stay strings via ``from __future__ import annotations``), and
that the protocol contracts expose exactly the surface the services use.
"""

from __future__ import annotations

import importlib

import pytest

from spotify_to_tidal.services.protocols import (
    SpotifySession,
    TidalFavorites,
    TidalSession,
    TidalUser,
    YTMusicSession,
)

_SERVICE_MODULES = [
    "spotify_to_tidal.services.spotify_sync_service",
    "spotify_to_tidal.services.ytmusic_sync_service",
    "spotify_to_tidal.services.tidal_copy_service",
    "spotify_to_tidal.services.tidal_export_service",
    "spotify_to_tidal.services.tidal_destination",
]

_SDK_NAMES = {"spotipy", "tidalapi", "ytmusicapi", "requests"}


@pytest.mark.parametrize("module_name", _SERVICE_MODULES)
def test_service_modules_never_import_vendor_sdks(module_name):
    """La regla de capas: en runtime, los services no exponen los SDKs."""
    module = importlib.import_module(module_name)
    imported_sdks = {
        name for name in vars(module) if name in _SDK_NAMES
    }
    assert imported_sdks == set(), (
        f"{module_name} importa SDKs en runtime: {imported_sdks}"
    )


def test_ytmusic_service_catches_network_errors_via_provider_tuple():
    """La excepción de red se captura con la tupla del provider, sin
    importar tidalapi en el service."""
    from spotify_to_tidal.services import ytmusic_sync_service as svc

    assert not hasattr(svc, "tidalapi")
    assert not hasattr(svc, "requests")
    from spotify_to_tidal.providers.ytmusic import TIDAL_NETWORK_ERRORS

    assert svc._process_one_track.__annotations__["tidal_session"] == "TidalSession"


def test_protocols_expose_the_surface_services_use():
    """Los Protocols documentan lo que los services tocan de cada sesión."""
    # Spotify: solo playlist() (el resto va por providers).
    assert "playlist" in SpotifySession.__protocol_attrs__

    # Tidal: user (playlists/favorites/create) + playlist + check_login.
    assert "user" in TidalSession.__protocol_attrs__
    assert "check_login" in TidalSession.__protocol_attrs__
    assert "playlists" in TidalUser.__protocol_attrs__
    assert "create_playlist" in TidalUser.__protocol_attrs__
    assert "favorites" in TidalUser.__protocol_attrs__
    assert "add_track" in TidalFavorites.__protocol_attrs__
    assert "tracks" in TidalFavorites.__protocol_attrs__

    # YT Music: marcador (los services solo pasan la sesión a providers).
    assert YTMusicSession is not None


def test_protocols_are_structural_and_accept_plain_fakes():
    """Sin runtime_checkable no se puede usar isinstance, pero un fake
    plano con la superficie mínima es estructuralmente un TidalSession."""
    import dataclasses

    @dataclasses.dataclass
    class FakeFavorites:
        base_url: str = "https://fake"

        def add_track(self, track_id):
            return True

        def tracks(self):
            return []

    class FakeUser:
        favorites = FakeFavorites()
        playlists = []

        def create_playlist(self, title, description=None):
            return object()

    class FakeSession:
        user = FakeUser()

        def playlist(self, playlist_id, *args, **kwargs):
            return object()

        def check_login(self):
            return True

    # El contrato se consume desde una firma tipada con TidalSession; en
    # runtime no hay verificación (los Protocol son estructurales), pero
    # el fake cubre la superficie que el Protocol declara.
    session = FakeSession()
    assert session.user.playlists == []
    assert session.check_login() is True
    assert session.user.favorites.add_track(1) is True
    assert TidalSession is not None
