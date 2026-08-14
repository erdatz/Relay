# -*- mode: python ; coding: utf-8 -*-
# Receta PyInstaller del engine empaquetado (relay-core).
#
# Uso (desde la raíz del repo, con el .venv activo):
#   .venv/Scripts/python.exe -m PyInstaller relay-core.spec --noconfirm \
#       --distpath src-tauri/binaries --workpath src-tauri/target/pyinstaller
#
# El exe resultante (src-tauri/binaries/relay-core.exe) debe reemplazar al
# sidecar con sufijo de tripleta: relay-core-x86_64-pc-windows-msvc.exe
# (Tauri lo resuelve por nombre al empaquetar; ver tauri.conf.json
# bundle.externalBin).

from PyInstaller.utils.hooks import collect_submodules

hiddenimports = collect_submodules("spotify_to_tidal")

a = Analysis(
    ["relay_core_launcher.py"],
    pathex=["src"],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "test", "unittest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="relay-core",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
