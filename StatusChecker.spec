# -*- mode: python ; coding: utf-8 -*-
# ═══════════════════════════════════════════════════════════════════
# StatusChecker.spec  —  PyInstaller build spec
# Run:  pyinstaller StatusChecker.spec --clean --noconfirm
# ═══════════════════════════════════════════════════════════════════

import os, sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH)

# ── Icons ─────────────────────────────────────────────────────────
ICON_ICO = ROOT / "icon.ico"   # taskbar / EXE embedded icon (Windows .ico)
ICON_PNG = ROOT / "icon.png"   # in-app image via PIL

if not ICON_ICO.exists():
    print("[spec] icon.ico not found — building without EXE icon")
    ICON_ICO = None

# ── Data files ────────────────────────────────────────────────────
datas = [
    # Core logic (loaded via importlib at runtime)
    (str(ROOT / "status-checker.py"), "."),
    # .ico bundled so gui.py can call self.iconbitmap() at runtime
    (str(ROOT / "icon.ico"), ".") if ICON_ICO else None,
    # .png bundled for any PIL/CTkImage in-app display
    (str(ICON_PNG), ".") if ICON_PNG.exists() else None,
]
datas = [d for d in datas if d is not None]

# customtkinter assets (themes, fonts, images)
try:
    import customtkinter
    ctk_root = Path(customtkinter.__file__).parent
    datas += collect_data_files("customtkinter", includes=["**/*"])
    print(f"[spec] customtkinter data included from {ctk_root}")
except Exception as e:
    print(f"[spec] customtkinter data warning: {e}")

# certifi SSL certs (needed by requests / aiohttp)
try:
    import certifi
    datas += [(certifi.where(), "certifi")]
    print("[spec] certifi certs included")
except Exception:
    pass

# ── Hidden imports ────────────────────────────────────────────────
hidden = [
    # GUI
    "customtkinter",
    "tkinter", "tkinter.filedialog", "tkinter.messagebox",
    "PIL", "PIL.Image", "PIL.ImageTk",
    # Async HTTP
    "aiohttp", "aiohttp.connector", "aiohttp.client", "aiohttp.web",
    "aiohttp_socks",
    "yarl", "multidict", "frozenlist", "async_timeout", "attrs",
    # Data
    "pandas", "pandas.io.parsers", "pandas.io.excel",
    "openpyxl", "openpyxl.styles", "openpyxl.utils",
    "xlrd",
    # Tor
    "stem", "stem.process", "stem.control", "stem.signal",
    # HTTP
    "requests", "certifi", "charset_normalizer", "idna", "urllib3",
    # Stdlib extras
    "csv", "json", "glob", "re", "asyncio", "threading", "importlib.util",
    "importlib.machinery",
]
hidden += collect_submodules("aiohttp")
hidden += collect_submodules("customtkinter")

# ── Analysis ──────────────────────────────────────────────────────
a = Analysis(
    [str(ROOT / "gui.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib", "scipy", "notebook", "jupyter",
        "IPython", "pytest", "setuptools", "distutils",
        "numpy.testing", "pandas.tests",
        "tkinter.test",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    name="StatusChecker",
    debug=False,
    strip=False,
    upx=True,
    upx_exclude=["vcruntime140.dll", "python*.dll"],
    console=False,
    icon=str(ICON_ICO) if ICON_ICO else None,
    version=None,
)
