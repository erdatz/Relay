"""Top-level package for spotify_to_tidal.

The package is organised in 5 layers (innermost first):

* :mod:`spotify_to_tidal.domain` — pure business logic (no I/O).
* :mod:`spotify_to_tidal.providers` — adapters to external APIs.
* :mod:`spotify_to_tidal.services` — use-case orchestrators.
* :mod:`spotify_to_tidal.infrastructure` — cross-cutting (cache, retry, …).
* :mod:`spotify_to_tidal.config` — config loading + validation.

Presentation layers (no business logic):

* :mod:`spotify_to_tidal.cli` — CLI entry point.
* :mod:`spotify_to_tidal.scripts` — standalone tools.
"""

__version__ = "2.0.0"
