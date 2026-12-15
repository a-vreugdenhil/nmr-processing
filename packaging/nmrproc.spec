# PyInstaller recipe for the installed builds. Run from the repository root:
#     pyinstaller --noconfirm packaging/nmrproc.spec
# Result: dist/ExcaliNMR/ (Windows, Linux) or dist/ExcaliNMR.app (macOS).
# The program is shown as ExcaliNMR; the Python package, the macOS bundle identifier and the
# .nmrproc session type keep the original name so upgrades and file associations carry over.
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files

ROOT = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is provided by PyInstaller
sys.path.insert(0, str(ROOT / "src"))
from nmrproc import __version__  # noqa: E402

NUMERIC_VERSION = re.match(r"\d+(\.\d+)*", __version__).group(0)  # 0.1.0b1 -> 0.1.0
ICONS = ROOT / "packaging" / "icons"
# macOS signing: set by the release workflow only when an Apple Developer ID is configured.
# Without it PyInstaller signs "ad hoc", which runs but is not trusted by Gatekeeper.
SIGN_IDENTITY = os.environ.get("NMRPROC_CODESIGN_IDENTITY") or None
ENTITLEMENTS = ROOT / "packaging" / "macos" / "entitlements.plist"

# Parts of Qt and Python the program never uses: leaving them out keeps the download smaller.
EXCLUDES = [
    "tkinter", "_tkinter", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
    "PySide2", "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DRender", "PySide6.QtBluetooth",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtGraphs", "PySide6.QtLocation",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtNetworkAuth",
    "PySide6.QtNfc", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtPositioning",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuick3D", "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets", "PySide6.QtRemoteObjects", "PySide6.QtScxml",
    "PySide6.QtSensors", "PySide6.QtSerialBus", "PySide6.QtSerialPort", "PySide6.QtSpatialAudio",
    "PySide6.QtSql", "PySide6.QtStateMachine", "PySide6.QtTest", "PySide6.QtTextToSpeech",
    "PySide6.QtWebChannel", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets", "PySide6.QtWebSockets", "PySide6.QtWebView",
]

a = Analysis(  # noqa: F821
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT / "src")],
    # The GPL travels with every copy: LICENSE sits next to the program (Windows) or in
    # ExcaliNMR.app/Contents/Resources (macOS).
    datas=collect_data_files("nmrproc", includes=["gui/resources/*.png"])  # icon, splash
    + [(str(ROOT / "LICENSE"), ".")],
    # Matplotlib loads its file writers only when saving, so PyInstaller cannot see them:
    # list every one the program offers (beta 1 lacked PDF). --self-test writes each format.
    hiddenimports=["matplotlib.backends.backend_qtagg", "matplotlib.backends.backend_agg",
                   "matplotlib.backends.backend_pdf", "matplotlib.backends.backend_svg",
                   "matplotlib.backends.backend_ps", "PIL.TiffImagePlugin",
                   "PIL.PngImagePlugin"],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="ExcaliNMR",
    console=False,  # a windowed app: no black console window
    icon=str(ICONS / ("nmrproc.icns" if sys.platform == "darwin" else "nmrproc.ico")),
    upx=False,
    codesign_identity=SIGN_IDENTITY if sys.platform == "darwin" else None,
    entitlements_file=str(ENTITLEMENTS) if SIGN_IDENTITY and sys.platform == "darwin" else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="ExcaliNMR", upx=False)  # noqa: F821

if sys.platform == "darwin":
    app = BUNDLE(  # noqa: F821
        coll,
        name="ExcaliNMR.app",
        icon=str(ICONS / "nmrproc.icns"),
        bundle_identifier="io.github.a-vreugdenhil.nmrproc",
        version=NUMERIC_VERSION,
        info_plist={
            "CFBundleName": "ExcaliNMR",
            "CFBundleDisplayName": "ExcaliNMR",
            "CFBundleShortVersionString": NUMERIC_VERSION,
            "CFBundleVersion": NUMERIC_VERSION,
            "NSHumanReadableCopyright": f"ExcaliNMR {__version__}, Copyright 2026 A. Vreugdenhil, GPL-3.0-or-later",
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "14.0",  # numpy, scipy and PySide6 wheels need 14+
            # Double-clicking a .nmrproc session file in Finder opens it in ExcaliNMR.
            "CFBundleDocumentTypes": [{
                "CFBundleTypeName": "ExcaliNMR session",
                "CFBundleTypeRole": "Editor",
                "LSHandlerRank": "Owner",
                "LSItemContentTypes": ["io.github.a-vreugdenhil.nmrproc.session"],
            }],
            "UTExportedTypeDeclarations": [{
                "UTTypeIdentifier": "io.github.a-vreugdenhil.nmrproc.session",
                "UTTypeDescription": "ExcaliNMR session",
                "UTTypeConformsTo": ["public.json", "public.data"],
                "UTTypeTagSpecification": {"public.filename-extension": ["nmrproc"]},
            }],
        },
    )
