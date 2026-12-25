# Third-Party Notices

Recorder is built with open-source components. Before distributing a binary or MSIX, include the exact license texts and copyright notices for the versions actually bundled, and review the FFmpeg license decision below.

| Component | Purpose | License / notes |
|---|---|---|
| Python 3.12 | Runtime (bundled by PyInstaller) | PSF License |
| PySide6 / Qt 6 | Desktop UI, SVG, multimedia | LGPLv3 / GPLv3 / Qt commercial terms, depending on use; Qt plugins and platform libraries are bundled by PyInstaller |
| sounddevice / PortAudio | WASAPI capture | MIT / MIT-style PortAudio license |
| NumPy | PCM, waveform and peak arrays | BSD-3-Clause |
| imageio-ffmpeg | Development FFmpeg binary locator | BSD-2-Clause package; the bundled FFmpeg executable has its own license (see below) |
| FFmpeg | AAC encode/decode, WAV export, trimming, denoise, waveform decode | **The FFmpeg 9.0.2 essentials binary currently in the development environment identifies GPLv3 terms:** `ffmpeg -L` prints “GNU General Public License … version 3”. Distributing it with Recorder requires GPLv3 compliance (including applicable source/offer obligations) or replacing it with an LGPL-compatible build. `packaging/recorder.spec` prefers `vendor/ffmpeg/ffmpeg.exe` when present; provide appropriate notices/source for whichever binary ships. |
| send2trash | Recycle Bin deletion | BSD-3-Clause |
| platformdirs | Per-user directories | MIT |
| faster-whisper | Local offline transcription | MIT; model weights have separate licenses/terms and are downloaded separately, not bundled |
| CTranslate2 / PyAV / tokenizers / Hugging Face Hub | Transcription runtime dependencies | Respective open-source licenses; review bundled DLLs before release |
| pytest / pytest-qt / ruff / mypy | Development and test only, not required at runtime | Respective open-source licenses |
| PyInstaller | Frozen executable packaging | GPLv2 with bootloader exception |

Recorder's own source is provided as this development workspace. No third-party component is relicensed by Recorder. This file is an engineering inventory, not legal advice; confirm obligations with the release owner before publishing an installer.
