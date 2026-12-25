"""Waveform aggregation and streaming peak extraction tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.audio.waveform import aggregate_peaks, aggregate_time_range, compute_waveform
from tests.helpers import write_test_wav


def test_aggregate_peaks_uses_maximum_per_column() -> None:
    peaks = np.array([0.1, 0.9, 0.2, 0.8, 0.3, 0.7], dtype=np.float32)
    np.testing.assert_allclose(aggregate_peaks(peaks, 3), [0.9, 0.8, 0.7])
    assert aggregate_peaks(peaks, 0).size == 0
    np.testing.assert_allclose(aggregate_peaks([], 4), [0, 0, 0, 0])


def test_aggregate_peaks_spreads_fewer_samples_across_columns() -> None:
    output = aggregate_peaks(np.array([0.25, 0.75], dtype=np.float32), 4)
    assert output.size == 4
    assert float(output.max()) == pytest.approx(0.75)
    assert float(output.min()) >= 0.0


def test_aggregate_time_range_ignores_outside_buckets() -> None:
    peaks = np.array([1.0] * 10 + [0.1] * 10 + [0.8] * 10, dtype=np.float32)
    visible = aggregate_time_range(peaks, peaks_per_second=10, start_seconds=1.0, end_seconds=2.0, columns=5)
    np.testing.assert_allclose(visible, [0.1] * 5)
    empty = aggregate_time_range(peaks, 10, 2.0, 2.0, 5)
    np.testing.assert_allclose(empty, [0.0] * 5)


def test_compute_waveform_from_real_wav(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=2.0, amplitude=0.5)
    waveform = compute_waveform(wav, ffmpeg.executable)
    assert waveform.peaks_per_second == 100
    assert waveform.peaks.size == 200
    assert float(waveform.peaks.max()) == pytest.approx(0.5, abs=0.02)
    assert float(waveform.peaks.min()) >= 0.0
    assert float(waveform.peaks.max()) <= 1.0


def test_compute_waveform_rejects_missing_file(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    from recorder.errors import AudioProcessingError

    with pytest.raises(AudioProcessingError):
        compute_waveform(tmp_path / "missing.m4a", ffmpeg.executable)
