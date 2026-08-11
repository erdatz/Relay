# -*- coding: utf-8 -*-
"""Eliminar dead code (domain/models + adapters). Script temporal."""

import io

# ---------- 1) ytmusic/__init__.py: quitar el export del adapter ----------
p = "src/spotify_to_tidal/providers/ytmusic/__init__.py"
src = io.open(p, encoding="utf-8").read()
old = "from .adapters import ytmusic_track_to_spotify_dict\n"
assert old in src, "import adapter no encontrado"
src = src.replace(old, "", 1)
old = '    "ytmusic_track_to_spotify_dict",\n'
assert old in src, "__all__ adapter no encontrado"
src = src.replace(old, "", 1)
io.open(p, "w", encoding="utf-8", newline="").write(src)
print("ytmusic/__init__.py OK")

# ---------- 2) test_exports.py: quitar la seccion de dataclass adapters ----------
p = "tests/unit/domain/test_exports.py"
src = io.open(p, encoding="utf-8").read()
old = "from spotify_to_tidal.domain.models import MatchResult, NotFoundResult\n"
assert old in src, "import models no encontrado"
src = src.replace(old, "", 1)
old = src[src.find("\n\n# ----------------------------------------------- dataclass adapters"):]
assert old.strip(), "seccion dataclass no encontrada"
src = src.replace(old, "\n", 1)
io.open(p, "w", encoding="utf-8", newline="").write(src)
print("test_exports.py OK")

# ---------- 3) test_ytmusic.py: quitar el import y el test del adapter ----------
p = "tests/unit/providers/test_ytmusic.py"
src = io.open(p, encoding="utf-8").read()
old = "from spotify_to_tidal.providers.ytmusic.adapters import (\n    ytmusic_track_to_spotify_dict,\n)\n"
if old not in src:
    old = "from spotify_to_tidal.providers.ytmusic.adapters import ytmusic_track_to_spotify_dict\n"
assert old in src, "import adapters no encontrado"
src = src.replace(old, "", 1)
start = src.find("\n\ndef test_ytmusic_track_to_spotify_dict_minimum_shape():")
end = src.find("\n\ndef test_open_ytmusic_session_missing_file_raises():")
assert start != -1 and end != -1 and start < end, "test adapter no encontrado"
src = src[:start] + src[end:]
io.open(p, "w", encoding="utf-8", newline="").write(src)
print("test_ytmusic.py OK")

# ---------- 4) git rm de los archivos muertos ----------
print("ARCHIVOS LISTOS PARA git rm: src/spotify_to_tidal/domain/models/ src/spotify_to_tidal/providers/ytmusic/adapters.py")
