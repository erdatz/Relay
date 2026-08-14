"""Punto de entrada del engine empaquetado (relay-core.exe, PyInstaller).

El shell Tauri invoca al engine como ``<engine> <module> [args...]``
(PyInstaller onefile no acepta ``python -m``/``-c``). Este launcher
despacha al módulo pedido con el MISMO contrato que en dev
(``python -m <module> <args...>``): normaliza ``sys.argv`` quitando el
nombre del módulo para que cada ``main()`` vea sus argumentos tal cual
(ninguno de los tres recibe args explícitos: leen ``sys.argv``).

Módulos que el shell puede pedir:

* ``spotify_to_tidal`` — CLI completo (sync, listados, copias).
* ``spotify_to_tidal.scripts.auth_desktop`` — sesiones OAuth (Spotify/Tidal).
* ``spotify_to_tidal.scripts.ytmusic_browser_setup`` — conexión manual YT.
"""

from __future__ import annotations

import importlib
import sys

# (módulo a importar, atributo a invocar) — el contrato de strings vive en
# src-tauri/src/python.rs (module_args).
_MODULES = {
    "spotify_to_tidal": ("spotify_to_tidal.cli.app", "main"),
    "spotify_to_tidal.scripts.auth_desktop": (
        "spotify_to_tidal.scripts.auth_desktop",
        "main",
    ),
    "spotify_to_tidal.scripts.ytmusic_browser_setup": (
        "spotify_to_tidal.scripts.ytmusic_browser_setup",
        "main",
    ),
}


def _dispatch(module: str) -> int:
    entry = _MODULES.get(module)
    if entry is None:
        print(f"relay-core: módulo desconocido: {module}", file=sys.stderr)
        return 2
    # El engine ve argv sin el nombre del módulo (igual que en dev).
    sys.argv = [sys.argv[0]] + sys.argv[2:]
    getattr(importlib.import_module(entry[0]), entry[1])()
    return 0


def main() -> int:
    if len(sys.argv) < 2:
        print("uso: relay-core <modulo> [args...]", file=sys.stderr)
        return 2
    return _dispatch(sys.argv[1])


if __name__ == "__main__":
    sys.exit(main())
