# Integration tests

This directory is intentionally empty.

The sync flows hit real external APIs (Spotify, Tidal, YouTube Music) and
require live credentials (Spotify developer app, Tidal account, Google
OAuth). No credentials are stored in the repo (see the token policy in
`src/spotify_to_tidal/infrastructure/session_paths.py`), so an automated
integration suite cannot run here.

Everything that can be tested without the network is covered in
`tests/unit/` with duck-typed fakes:

- providers: `test_tidal_auth.py`, `test_tidal_search.py`,
  `test_tidal_playlists.py`, `test_tidal_patches.py`,
  `test_spotify_auth.py`, `test_ytmusic*.py`
- services: `test_spotify_sync_service.py`, `test_tidal_copy_service.py`,
  `test_ytmusic_sync_service.py`, `test_analyze_parallel.py`
- infrastructure: `test_cache*.py`, `test_rate_limiter.py`, `test_retry.py`,
  `test_session_paths.py`

Manual end-to-end validation is the CLI itself (`spotify_to_tidal`), run
with a real `config.yml` — see the README at the repo root.
