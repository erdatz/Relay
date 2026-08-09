"""Use-case orchestrators.

Each service module composes one or more providers with the domain
matching/exports + infrastructure (cache, rate limiter, retry) to
fulfil a single user-facing workflow.

Modules:

* :mod:`.spotify_sync_service` — Spotify → Tidal (playlists + favorites)
* :mod:`.tidal_copy_service` — Tidal → Tidal (between accounts)
* :mod:`.tidal_export_service` — Tidal favorites → Tidal playlist
* :mod:`.ytmusic_sync_service` — YouTube Music → Tidal
"""
