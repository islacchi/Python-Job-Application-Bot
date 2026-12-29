# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Job Apply Bot desktop app (onedir, windowed)."""

from pathlib import Path

project_root = Path(SPECPATH)
icon_path = project_root / "assets" / "icon.ico"
version_file = project_root / "installer" / "version_info.txt"

datas = [(str(icon_path), "assets")]
# The stylesheet is read from disk at runtime by ui.theme.
theme_qss = project_root / "ui" / "theme" / "theme.qss"
if theme_qss.exists():
    datas.append((str(theme_qss), "ui/theme"))
vendor = project_root / "vendor"
if vendor.exists():
    datas.append((str(vendor), "vendor"))

a = Analysis(
    ["desktop.py"],
    pathex=[str(project_root)],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="JobApplyBot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_path) if icon_path.exists() else None,
    version=str(version_file) if version_file.exists() else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="JobApplyBot",
)
