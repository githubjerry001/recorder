"""Shared audio fixtures and recording factories for tests."""

from __future__ import annotations

import math
import wave
from pathlib import Path

import numpy as np

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.models import Recording
from recorder.services.files import finalize_recording


def write_test_wav(
    path: Path,
    *,
    seconds: float = 2.0,
    sample_rate: int = 44100,
    frequency: float = 440.0,
    amplitude: float = 0.5,
) -> Path:
    """Write a deterministic sine-wave PCM16 mono WAV file."""

    timeline = np.arange(max(1, int(round(seconds * sample_rate))), dtype=np.float64) / sample_rate
    samples = (np.sin(2.0 * math.pi * frequency * timeline) * amplitude * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(samples.tobytes())
    return path


def create_finalized_recording(
    tmp_path: Path,
    database: Database,
    ffmpeg: FFmpeg,
    *,
    seconds: float = 2.0,
    markers: list[tuple[float, str]] | None = None,
    name: str | None = None,
) -> Recording:
    """Create a real M4A recording plus metadata in the database for service tests."""

    wav_path = write_test_wav(tmp_path / "capture.wav", seconds=seconds)
    save_dir = tmp_path / "Recordings"
    save_dir.mkdir(parents=True, exist_ok=True)
    from datetime import datetime

    created = datetime(2026, 12, 25, 10, 30, 0).astimezone()
    return finalize_recording(
        database=database,
        ffmpeg=ffmpeg,
        wav_path=wav_path,
        save_directory=save_dir,
        created_at_local=created,
        markers=markers or [],
        noise_reduction=False,
        display_name_base=name,
    )
