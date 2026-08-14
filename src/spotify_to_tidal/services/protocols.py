"""Session contracts (``Protocol``) for the service layer.

The services never import the vendor SDKs (``spotipy``, ``tidalapi``,
``ytmusicapi``) — only ``providers/`` does. These ``Protocol``s describe
the minimum session surface the services actually touch, so the seam is
explicit, the layer rule ("solo providers importa los SDKs") is enforced
by construction, and fakes/tests are structurally compatible.

The provider functions still take the real SDK session types; the
``Protocol`` is the contract for everything the services call directly on
the session objects.
"""

from __future__ import annotations

from typing import Any, Protocol


class SpotifySession(Protocol):
    """Minimal Spotify session surface used by the services.

    Every other access goes through ``providers.spotify`` (the fetch
    helpers receive the session and use spotipy internally).
    """

    def playlist(self, playlist_id: str, *args: Any, **kwargs: Any) -> dict[str, Any]: ...


class TidalFavorites(Protocol):
    """The user's Tidal favorites pseudo-collection.

    ``base_url`` / ``session`` are consumed by the provider pager
    (``providers.tidal.get_all_favorites``).
    """

    base_url: str
    session: Any

    def add_track(self, track_id: int) -> bool: ...
    def tracks(self) -> list[Any]: ...


class TidalUser(Protocol):
    """The logged-in Tidal user object (``tidal_session.user``)."""

    favorites: TidalFavorites
    playlists: list[Any]

    def create_playlist(self, title: str, description: str | None = None) -> Any: ...


class TidalSession(Protocol):
    """Minimal Tidal session surface used by the services.

    Every other access goes through ``providers.tidal`` (search, paging
    helpers) which receive the session and use tidalapi internally.
    """

    user: TidalUser

    def playlist(self, playlist_id: str, *args: Any, **kwargs: Any) -> Any: ...
    def check_login(self) -> bool: ...


class YTMusicSession(Protocol):
    """YouTube Music session.

    The services only hand it through to ``providers.ytmusic`` (search /
    browse / metadata), so the contract is intentionally empty: anything
    with the shape ``providers.ytmusic`` expects fits.
    """
