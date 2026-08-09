"""Pure business logic.

Modules in this package never import third-party clients (``spotipy``,
``tidalapi``, ``ytmusicapi``) so they can be unit-tested with zero mocks
and zero network access.

Sub-packages:

* :mod:`.models` — provider-agnostic entities (Track, Playlist, MatchResult)
* :mod:`.matching` — text normalisation + Spotify↔Tidal and YT↔Tidal scoring
* :mod:`.exports` — CSV + TXT writers
"""
