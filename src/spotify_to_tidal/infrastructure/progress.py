"""Shared live-progress emitter (the ``PROGRESS`` CLI contract)."""

from __future__ import annotations

import sys

__all__ = ["emit_progress"]


def emit_progress(matched: int, total: int, not_found: int) -> None:
    """Stream one ``PROGRESS <matched> <total> <not_found>`` line to stderr.

    The desktop app consumes these lines to render live progress;
    stderr + flush keeps them flowing even when stdout is block-buffered.
    """
    # El CR inicial pisa la barra tqdm que puede estar a mitad de linea en
    # el mismo flujo (tqdm no termina con newline): asi la linea PROGRESS
    # queda limpia para el parser de la app (el pump toma el tail posterior
    # al ultimo CR) y no se fusiona con la barra.
    print(f"\rPROGRESS {matched} {total} {not_found}", file=sys.stderr, flush=True)
