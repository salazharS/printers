# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

root = Path(SPECPATH).resolve().parent
web = root / "web"
assets = ["home.html", "printer_dashboard.html", "consumables_dashboard.html", "toner_dashboard.html", "trocas_dashboard.html", "eco_dashboard.html", "exchanges_dashboard.js", "panel_management.js", "table_columns.js", "table_conditions.js", "app_theme.css"]

a = Analysis(
    [str(root / "printers44_main.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(web / asset), "web") for asset in assets],
    hiddenimports=["servicemanager", "win32event", "win32service", "win32serviceutil", "win32timezone", "pythoncom", "pywintypes"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    name="printers44",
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
