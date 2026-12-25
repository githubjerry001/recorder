# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller single-file recipe for Recorder (produces dist/Recorder.exe)."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all, copy_metadata

PROJECT_ROOT = Path(SPECPATH).parent  # noqa: F821 - injected by PyInstaller
SRC = PROJECT_ROOT / "src"

datas = []
binaries = []
hiddenimports = []

# imageio-ffmpeg ships ffmpeg as package data; faster-whisper needs its bundled Silero
# VAD ONNX asset when vad_filter=True. Collect package data for both.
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

icon_file = PROJECT_ROOT / "packaging" / "recorder.ico"

exe = EXE(  # noqa: F821
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="Recorder",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    # Extract beside the launch directory instead of %TEMP%. On locked-down Windows
    # sessions AppData Temp may reject directory creation; a onefile exe copied to a
    # normal writable folder must still start when double-clicked there.
    runtime_tmpdir=".",
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon_file) if icon_file.is_file() else None,
)
