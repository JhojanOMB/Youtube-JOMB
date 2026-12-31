# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all

project = Path(SPECPATH)
yt_dlp_datas, yt_dlp_binaries, yt_dlp_hidden = collect_all("yt_dlp")
ejs_datas, ejs_binaries, ejs_hidden = collect_all("yt_dlp_ejs")
node_datas, node_binaries, node_hidden = collect_all("nodejs_wheel")
ffmpeg_datas, ffmpeg_binaries, ffmpeg_hidden = collect_all("imageio_ffmpeg")

a = Analysis(
    [str(project / "run.py")],
    pathex=[str(project)],
    binaries=yt_dlp_binaries + ejs_binaries + node_binaries + ffmpeg_binaries,
    datas=[
        (str(project / "VERSION"), "."),
        (str(project / "iconos" / "icono.ico"), "iconos"),
        (str(project / "ui" / "logos" / "JOMB.svg"), "ui/logos"),
        (str(project / "ui" / "styles" / "dark.qss"), "ui/styles"),
        (str(project / "ui" / "styles" / "light.qss"), "ui/styles"),
        (str(project / "ui" / "icons"), "ui/icons"),
    ] + yt_dlp_datas + ejs_datas + node_datas + ffmpeg_datas,
    hiddenimports=["PySide6.QtSvg"] + yt_dlp_hidden + ejs_hidden + node_hidden + ffmpeg_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "customtkinter", "ttkbootstrap"],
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
    name="Youtube-JOMB",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(project / "iconos" / "icono.ico"),
)
