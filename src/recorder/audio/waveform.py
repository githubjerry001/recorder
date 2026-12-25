"""Streaming peak extraction and viewport aggregation for responsive waveform drawing."""

from __future__ import annotations

import subprocess
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from recorder.errors import AudioProcessingError
from recorder.models import WaveformData

PEAKS_PER_SECOND = 100
_DECODE_SAMPLE_RATE = 8000
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def compute_waveform(
    audio_path: str | Path,
    ffmpeg_executable: str,
    *,
    peaks_per_second: int = PEAKS_PER_SECOND,
    sample_rate: int = _DECODE_SAMPLE_RATE,
) -> WaveformData:
    """Decode audio in a pipe and keep only bucket maxima, never the full PCM stream."""

    if peaks_per_second <= 0 or sample_rate % peaks_per_second != 0:
        raise ValueError("sample_rate must be divisible by peaks_per_second")
    bucket_samples = sample_rate // peaks_per_second
    command = [
        ffmpeg_executable,
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-vn",
        "-map",
        "0:a:0",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "f32le",
        "pipe:1",
    ]
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=_NO_WINDOW,
        )
    except OSError as error:
        raise AudioProcessingError(f"无法启动波形分析：{type(error).__name__}") from error
    assert process.stdout is not None and process.stderr is not None
    remainder = np.empty(0, dtype=np.float32)
    collected: list[np.ndarray] = []
    try:
        while True:
            chunk = process.stdout.read(65536 * 4)
            if not chunk:
                break
            usable = len(chunk) - (len(chunk) % 4)
            samples = np.frombuffer(chunk[:usable], dtype="<f4").astype(np.float32, copy=False)
            if usable == 0:
                continue
            buffer = np.concatenate((remainder, samples)) if remainder.size else samples
            bucket_count = buffer.size // bucket_samples
            if bucket_count:
                ready = buffer[: bucket_count * bucket_samples].reshape(bucket_count, bucket_samples)
                collected.append(np.abs(ready).max(axis=1))
                remainder = buffer[bucket_count * bucket_samples :].copy()
            else:
                remainder = buffer.copy()
        error_output = process.stderr.read().decode("utf-8", errors="replace")
        return_code = process.wait()
    except Exception:
        process.kill()
        process.stdout.close()
        process.stderr.close()
        process.wait()
        raise
    finally:
        if process.stdout and not process.stdout.closed:
            process.stdout.close()
        if process.stderr and not process.stderr.closed:
            process.stderr.close()
    if return_code != 0:
        last_line = error_output.strip().splitlines()[-1:] or ["未知错误"]
        raise AudioProcessingError(f"无法读取音频波形：{last_line[0][:300]}")
    if remainder.size:
        collected.append(np.array([float(np.abs(remainder).max())], dtype=np.float32))
    peaks = np.concatenate(collected) if collected else np.empty(0, dtype=np.float32)
    return WaveformData(peaks_per_second=peaks_per_second, peaks=np.clip(peaks, 0.0, 1.0))


def aggregate_peaks(peaks: np.ndarray, columns: int) -> np.ndarray:
    """Downsample any peak array to at most one maximum per display column."""

    if columns <= 0:
        return np.empty(0, dtype=np.float32)
    source = np.asarray(peaks, dtype=np.float32).reshape(-1)
    if source.size == 0:
        return np.zeros(columns, dtype=np.float32)
    output = np.zeros(columns, dtype=np.float32)
    edges = np.linspace(0, source.size, columns + 1).astype(np.int64)
    for column in range(columns):
        start, end = int(edges[column]), int(edges[column + 1])
        if end > start:
            output[column] = float(source[start:end].max())
    return output


def aggregate_time_range(
    peaks: np.ndarray,
    peaks_per_second: int,
    start_seconds: float,
    end_seconds: float,
    columns: int,
) -> np.ndarray:
    """Aggregate only the peak buckets intersecting a visible time range."""

    source = np.asarray(peaks, dtype=np.float32).reshape(-1)
    if columns <= 0 or source.size == 0 or end_seconds <= start_seconds or peaks_per_second <= 0:
        return np.zeros(max(0, columns), dtype=np.float32)
    start_index = max(0, int(start_seconds * peaks_per_second))
    end_index = min(source.size, max(start_index + 1, int(np.ceil(end_seconds * peaks_per_second))))
    visible = source[start_index:end_index]
    if visible.size == 0:
        return np.zeros(columns, dtype=np.float32)
    if visible.size <= columns:
        output = np.zeros(columns, dtype=np.float32)
        output[: min(columns, visible.size)] = visible[:columns]
        return output
    return aggregate_peaks(visible, columns)


def peaks_to_columns(peaks: Sequence[float] | np.ndarray, columns: int) -> np.ndarray:
    """Convert any numeric peak sequence to a fixed-width float32 display array."""

    return aggregate_peaks(np.asarray(peaks, dtype=np.float32), columns)
