# -*- mode: python ; coding: utf-8 -*-
# Fabrication de Vigie.exe :  pyinstaller --noconfirm packaging/windows/vigie.spec
import os
from PyInstaller.utils.hooks import collect_all

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))

datas = [
    (os.path.join(ROOT, "vigie", "pages"), os.path.join("vigie", "pages")),
    (os.path.join(ROOT, "vigie", "scripts"), os.path.join("vigie", "scripts")),
    (os.path.join(ROOT, "icones", "vigie.svg"), "icones"),
    (os.path.join(ROOT, "icones", "vigie.ico"), "icones"),
]
binaries, hidden = [], []
# Traduction : bibliothèques compilées livrées dans les paquets.
for pkg in ("ctranslate2", "sentencepiece"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hidden += h

a = Analysis(
    [os.path.join(SPECPATH, "lancement.py")],
    pathex=[ROOT],
    datas=datas,
    binaries=binaries,
    hiddenimports=hidden + ["vigie.verifier"],
    excludes=["tkinter", "matplotlib", "IPython", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Vigie",
    icon=os.path.join(ROOT, "icones", "vigie.ico"),
    console=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Vigie")
