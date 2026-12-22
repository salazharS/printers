# -*- mode: python ; coding: utf-8 -*-
"""Spec unico do PyInstaller (Fase 6): fonte do bundle.

tools/build_printers44.ps1 compila a partir deste arquivo (nao monta
flags --add-data/--collect-all por fora), entao spec e build nao
divergem. Assets vem de printers44.asset_manifest (web/ + seeds/,
derivados das pastas). Sem UPX: empacotador a mais quebra assinatura
futura e antivirus, e o ganho de tamanho nao paga o risco.
"""
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all

root = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(root))
from printers44.asset_manifest import asset_manifest

datas = [(str(source), destination) for source, destination in asset_manifest(root)]
binaries = []
hiddenimports = [
    "servicemanager", "win32event", "win32service", "win32serviceutil",
    "win32timezone", "pythoncom", "pywintypes",
]
for package in ("ldap3", "cryptography"):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

a = Analysis(
    [str(root / "printers44_main.py")],
    pathex=[str(root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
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
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
