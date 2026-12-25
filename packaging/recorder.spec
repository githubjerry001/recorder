# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir recipe for Recorder (run with `python -m PyInstaller packaging/recorder.spec`)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

PROJECT_ROOT = Path(SPECPATH).parent  # noqa: F821 - injected by PyInstaller
SRC = PROJECT_ROOT / "src"

datas = []
binaries = []
hiddenimports = []

# imageio-ffmpeg stores its executable and faster-whisper stores its Silero VAD ONNX
# asset as package data; collect both explicitly so the frozen app matches source runs.
for package in ("imageio_ffmpeg", "faster_whisper"):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

# huggingface_hub decides whether to use Xet by checking the hf_xet distribution
# metadata, not merely by importing the module. Keep the dist-info in the bundle.
datas += copy_metadata("hf_xet")

vendor_ffmpeg = PROJECT_ROOT / "vendor" / "ffmpeg" / "ffmpeg.exe"
if vendor_ffmpeg.is_file():
    binaries.append((str(vendor_ffmpeg), "vendor/ffmpeg"))

analysis = Analysis(
    [str(SRC / "recorder" / "__main__.py")],
    pathex=[str(SRC)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports + [
        "recorder.app",
        "faster_whisper",
        "hf_xet",
        "ctranslate2",
        "tokenizers",
        "av",
        "onnxruntime",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(analysis.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="Recorder",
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
)
coll = COLLECT(  # noqa: F821
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Recorder",
)
