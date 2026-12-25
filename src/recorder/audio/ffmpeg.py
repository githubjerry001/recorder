"""FFmpeg process wrapper for AAC/WAV encoding, probing, export and trimming."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from recorder.errors import AudioProcessingError

_DURATION_PATTERN = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_SAMPLE_RATE_PATTERN = re.compile(r"(\d+)\s*Hz")
_CODEC_PATTERN = re.compile(r"Audio:\s*([^\s,]+)")
_CHANNELS_PATTERN = re.compile(r"Hz,\s*([^,\n]+)")
_BITRATE_PATTERN = re.compile(r"(\d+)\s*kb/s")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

FORMAT_EXTENSIONS = {"aac": "m4a", "mp3": "mp3", "wma": "wma", "flac": "flac", "wav": "wav"}
_QUALITY_BITRATES = {"auto": "128k", "best": "192k", "high": "160k", "medium": "96k"}


def resolve_ffmpeg_executable(explicit: str | Path | None = None) -> str:
    """Locate an FFmpeg binary from an explicit path, environment override or bundled package."""

    candidates: list[str] = []
    if explicit:
        candidates.append(str(explicit))
    override = os.environ.get("RECORDER_FFMPEG")
    if override:
        candidates.append(override)
    if getattr(sys, "frozen", False):
        frozen_root = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
        candidates.append(str(frozen_root / "vendor" / "ffmpeg" / "ffmpeg.exe"))
        candidates.append(str(Path(sys.executable).parent / "vendor" / "ffmpeg" / "ffmpeg.exe"))
    try:
        import imageio_ffmpeg

        candidates.append(imageio_ffmpeg.get_ffmpeg_exe())
    except (ImportError, RuntimeError):
        pass
    found = shutil.which("ffmpeg")
    if found:
        candidates.append(found)
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise AudioProcessingError("未找到 FFmpeg，请重新安装应用或配置 RECORDER_FFMPEG。")


@dataclass(frozen=True, slots=True)
class AudioInfo:
    """Basic decoded-audio properties used by the UI and edit validation."""

    duration: float
    sample_rate: int
    channels: int
    codec: str = "unknown"
    bit_rate_kbps: int | None = None


class FFmpeg:
    """Small synchronous FFmpeg facade; call it from worker threads, never the Qt UI thread."""

    def __init__(self, executable: str | Path | None = None, timeout: float = 3600.0) -> None:
        self.executable = resolve_ffmpeg_executable(executable)
        self.timeout = timeout

    def _run_without_capture(self, args: list[str], timeout: float | None = None) -> str:
        try:
            completed = subprocess.run(
                [self.executable, "-hide_banner", "-nostdin", *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.timeout,
                creationflags=_NO_WINDOW,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioProcessingError(f"FFmpeg 无法完成音频处理：{type(error).__name__}") from error
        return completed.stdout + "\n" + completed.stderr

    def _run(self, args: list[str], timeout: float | None = None) -> None:
        try:
            completed = subprocess.run(
                [self.executable, "-hide_banner", "-nostdin", "-y", "-loglevel", "error", *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or self.timeout,
                creationflags=_NO_WINDOW,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise AudioProcessingError(f"FFmpeg 无法完成音频处理：{type(error).__name__}") from error
        if completed.returncode != 0:
            detail = completed.stderr.strip().splitlines()[-1:] or ["未知错误"]
            raise AudioProcessingError(f"音频处理失败：{detail[0][:300]}")

    @staticmethod
    def _temp_destination(destination: Path) -> Path:
        return destination.with_name(f".{destination.stem}.{uuid.uuid4().hex[:8]}.tmp{destination.suffix}")

    def probe(self, path: str | Path) -> AudioInfo:
        """Parse duration and audio stream properties from FFmpeg's input banner."""

        target = Path(path)
        if not target.is_file():
            raise AudioProcessingError("音频文件不存在。")
        output = self._run_without_capture(["-i", str(target)], timeout=30.0)
        duration_match = _DURATION_PATTERN.search(output)
        if duration_match is None:
            raise AudioProcessingError("无法读取音频信息，文件可能已损坏。")
        hours, minutes, seconds = duration_match.groups()
        duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
        sample_rate_match = _SAMPLE_RATE_PATTERN.search(output)
        codec_match = _CODEC_PATTERN.search(output)
        if sample_rate_match is None or codec_match is None:
            raise AudioProcessingError("音频文件不包含可识别的音频流。")
        channels = 1
        channels_match = _CHANNELS_PATTERN.search(output[sample_rate_match.end() :])
        if channels_match is not None:
            label = channels_match.group(1).strip().lower()
            if label.startswith("stereo"):
                channels = 2
            elif label.startswith("mono"):
                channels = 1
            else:
                count_match = re.search(r"(\d+)\s*channels", label)
                channels = int(count_match.group(1)) if count_match else 1
        bitrate_match = _BITRATE_PATTERN.search(output)
        return AudioInfo(
            duration=max(0.0, duration),
            sample_rate=int(sample_rate_match.group(1)),
            channels=channels,
            codec=codec_match.group(1),
            bit_rate_kbps=int(bitrate_match.group(1)) if bitrate_match else None,
        )

    def encode_m4a(
        self,
        source_wav: str | Path,
        destination_m4a: str | Path,
        *,
        noise_reduction: bool = False,
    ) -> AudioInfo:
        """Normalize a captured WAV to 44.1 kHz mono AAC-LC in an M4A container."""

        return self.encode_recording(
            source_wav,
            destination_m4a,
            recording_format="aac",
            audio_quality="auto",
            noise_reduction=noise_reduction,
        )

    def encode_recording(
        self,
        source_wav: str | Path,
        destination: str | Path,
        *,
        recording_format: str = "aac",
        audio_quality: str = "auto",
        noise_reduction: bool = False,
    ) -> AudioInfo:
        """Encode and normalize captured PCM into one of the Recorder format choices."""

        recording_format = recording_format.lower()
        if recording_format not in FORMAT_EXTENSIONS:
            raise AudioProcessingError("不支持的录音格式。")
        bitrate = _QUALITY_BITRATES.get(audio_quality, _QUALITY_BITRATES["auto"])
        source = Path(source_wav)
        destination_path = Path(destination)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._temp_destination(destination_path)
        args = ["-i", str(source), "-vn", "-map", "0:a:0"]
        if noise_reduction:
            args.extend(["-af", "afftdn=nf=-25"])
        args.extend(["-ar", "44100", "-ac", "1"])
        if recording_format == "aac":
            args.extend(
                [
                    "-c:a", "aac", "-profile:a", "aac_low", "-b:a", bitrate,
                    "-movflags", "+faststart", "-f", "mp4",
                ]
            )
        elif recording_format == "mp3":
            args.extend(["-c:a", "libmp3lame", "-b:a", bitrate, "-f", "mp3"])
        elif recording_format == "wma":
            args.extend(["-c:a", "wmav2", "-b:a", bitrate, "-f", "asf"])
        elif recording_format == "flac":
            args.extend(["-c:a", "flac", "-compression_level", "5", "-f", "flac"])
        else:
            args.extend(["-c:a", "pcm_s16le", "-f", "wav"])
        args.append(str(temporary))
        try:
            self._run(args)
            if not temporary.exists() or temporary.stat().st_size < 128:
                raise AudioProcessingError("编码后的音频文件为空。")
            os.replace(temporary, destination_path)
        finally:
            temporary.unlink(missing_ok=True)
        return self.probe(destination_path)

    def export(self, source: str | Path, destination: str | Path, output_format: str) -> AudioInfo:
        """Export as M4A (copy/encode) or WAV PCM (copy/decode)."""

        source_path = Path(source)
        destination_path = Path(destination)
        output_format = output_format.lower().lstrip(".")
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        if output_format not in {"m4a", "wav"}:
            raise AudioProcessingError("仅支持导出 M4A 或 WAV。")
        if source_path.suffix.lower().lstrip(".") == output_format:
            temporary = self._temp_destination(destination_path)
            try:
                shutil.copy2(source_path, temporary)
                os.replace(temporary, destination_path)
            finally:
                temporary.unlink(missing_ok=True)
            return self.probe(destination_path)
        if output_format == "m4a":
            return self.encode_m4a(source_path, destination_path)
        temporary = self._temp_destination(destination_path)
        try:
            self._run(
                [
                    "-i",
                    str(source_path),
                    "-vn",
                    "-map",
                    "0:a:0",
                    "-c:a",
                    "pcm_s16le",
                    "-ar",
                    "44100",
                    "-ac",
                    "1",
                    "-f",
                    "wav",
                    str(temporary),
                ]
            )
            os.replace(temporary, destination_path)
        finally:
            temporary.unlink(missing_ok=True)
        return self.probe(destination_path)

    def trim(
        self,
        source: str | Path,
        destination: str | Path,
        start_seconds: float,
        end_seconds: float,
    ) -> AudioInfo:
        """Keep ``[start_seconds, end_seconds)`` and re-encode in the destination container format."""

        if not (math.isfinite(start_seconds) and math.isfinite(end_seconds)):
            raise AudioProcessingError("剪辑时间必须为有效数字。")
        info = self.probe(source)
        if end_seconds > info.duration + 0.06:
            raise AudioProcessingError("剪辑结束时间超出录音时长。")
        end_seconds = min(end_seconds, info.duration)
        duration = end_seconds - start_seconds
        if start_seconds < 0 or duration < 0.05:
            raise AudioProcessingError("保留区间至少需要 0.05 秒。")
        destination_path = Path(destination)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        suffix = destination_path.suffix.lower()
        if suffix not in {".m4a", ".wav"}:
            raise AudioProcessingError("不支持的剪辑输出格式。")
        temporary = self._temp_destination(destination_path)
        codec_args = (
            [
                "-c:a",
                "aac",
                "-profile:a",
                "aac_low",
                "-b:a",
                "128k",
                "-ar",
                "44100",
                "-ac",
                "1",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
            ]
            if suffix == ".m4a"
            else ["-c:a", "pcm_s16le", "-ar", "44100", "-ac", "1", "-f", "wav"]
        )
        try:
            self._run(
                [
                    "-i",
                    str(source),
                    "-vn",
                    "-map",
                    "0:a:0",
                    "-ss",
                    f"{start_seconds:.6f}",
                    "-t",
                    f"{duration:.6f}",
                    *codec_args,
                    str(temporary),
                ]
            )
            if not temporary.exists() or temporary.stat().st_size < 64:
                raise AudioProcessingError("剪辑结果为空。")
            os.replace(temporary, destination_path)
        finally:
            temporary.unlink(missing_ok=True)
        return self.probe(destination_path)

    def decode_for_transcription(self, source: str | Path, destination_wav: str | Path) -> None:
        """Decode any supported input to the 16 kHz mono PCM WAV expected by faster-whisper."""

        destination_path = Path(destination_wav)
        destination_path.parent.mkdir(parents=True, exist_ok=True)
        self._run(
            [
                "-i",
                str(source),
                "-vn",
                "-map",
                "0:a:0",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                str(destination_path),
            ]
        )

    def version(self) -> str:
        """Return the first FFmpeg version banner line for diagnostics."""

        output = self._run_without_capture(["-version"], timeout=15.0)
        return next((line.strip() for line in output.splitlines() if line.strip()), "unknown")

    def creation_flags(self) -> int:
        """Expose ``CREATE_NO_WINDOW`` for other subprocess-based audio readers."""

        return int(_NO_WINDOW)


def audio_info_to_dict(info: AudioInfo) -> dict[str, Any]:
    """Convert audio properties to a JSON-friendly mapping for logs and diagnostics."""

    return {
        "duration": info.duration,
        "sample_rate": info.sample_rate,
        "channels": info.channels,
        "codec": info.codec,
        "bit_rate_kbps": info.bit_rate_kbps,
    }
