"""Capture state-machine, WAV caching, metering and lock-safety regression tests."""

from __future__ import annotations

import json
import threading
import wave
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

import recorder.audio.capture as capture_module
from recorder.audio.capture import (
    AudioCapture,
    AudioDevice,
    CaptureState,
    list_input_devices,
    select_input_device,
)


class FakeStream:
    """Audio stream double that asserts the callback lock is released while stopping."""

    def __init__(self, capture: AudioCapture) -> None:
        self.capture = capture
        self.stops = 0
        self.starts = 0
        self.closed = False

    def start(self) -> None:
        self.starts += 1

    def stop(self) -> None:
        self.stops += 1
        completed = threading.Event()

        def acquire_capture_lock() -> None:
            self.capture.live_peaks()
            completed.set()

        worker = threading.Thread(target=acquire_capture_lock)
        worker.start()
        worker.join(timeout=0.8)
        if not completed.is_set():
            raise AssertionError("capture lock was held while stream.stop() waited on another thread")

    def close(self) -> None:
        self.closed = True


def make_recording_capture(tmp_path: Path) -> tuple[AudioCapture, FakeStream]:
    capture = AudioCapture(tmp_path)
    capture._state = CaptureState.RECORDING  # noqa: SLF001
    capture._session_id = "session-test"  # noqa: SLF001
    capture._wav_path = tmp_path / "session-test.wav"  # noqa: SLF001
    capture._manifest_path = tmp_path / "session-test.session.json"  # noqa: SLF001
    capture._device = AudioDevice(1, "Test Mic", "Windows WASAPI", 44100, 1, True)  # noqa: SLF001
    capture._started_at_local = datetime.now().astimezone()  # noqa: SLF001
    capture._samplerate = 44100  # noqa: SLF001
    capture._channels = 1  # noqa: SLF001
    capture._bucket_capacity = 4410  # noqa: SLF001
    wav_file = open(capture._wav_path, "wb", buffering=0)  # noqa: SIM115, SLF001
    writer = wave.open(wav_file, "wb")  # noqa: SIM115
    writer.setnchannels(1)
    writer.setsampwidth(2)
    writer.setframerate(44100)
    capture._wav_file = wav_file  # noqa: SLF001
    capture._writer = writer  # noqa: SLF001
    stream = FakeStream(capture)
    capture._stream = stream  # noqa: SLF001
    return capture, stream


def block(frames: int, amplitude: int = 1000) -> np.ndarray:
    return np.full((frames, 1), amplitude, dtype=np.int16)


def test_select_input_device_prefers_saved_then_default_then_first() -> None:
    devices = [
        AudioDevice(1, "Mic A", "Windows WASAPI", 48000, 1, False),
        AudioDevice(2, "Mic B", "Windows WASAPI", 48000, 1, True),
    ]
    assert select_input_device(devices, "Mic A").index == 1
    assert select_input_device(devices, "missing").index == 2
    assert select_input_device([devices[0]]).index == 1
    assert select_input_device([], "anything") is None


def test_pause_resume_append_same_wav_and_stop_without_lock_deadlock(tmp_path: Path) -> None:
    capture, stream = make_recording_capture(tmp_path)
    capture.feed_test_block(block(4410, 2000))
    capture.pause()
    assert capture.state == CaptureState.PAUSED
    assert stream.stops == 1
    assert capture.duration_seconds == 0.1
    paused_manifest = json.loads(capture._manifest_path.read_text(encoding="utf-8"))  # noqa: SLF001
    assert paused_manifest["status"] == "paused"
    assert paused_manifest["duration"] == 0.1
    capture.resume()
    assert capture.state == CaptureState.RECORDING
    assert stream.starts == 1
    capture.feed_test_block(block(8820, 4000))
    assert capture.duration_seconds == 0.3
    # The single 8820-frame block crosses two 100 ms buckets and each is metered separately.
    peaks = capture.live_peaks()
    assert peaks.size == 3
    np.testing.assert_allclose(peaks, [2000 / 32768, 4000 / 32768, 4000 / 32768], atol=1e-4)
    result = capture.stop()
    assert stream.stops == 2 and stream.closed
    assert capture.state == CaptureState.IDLE
    assert result.frames == 13230
    assert result.duration == 0.3
    assert result.wav_path.is_file()
    assert json.loads(result.manifest_path.read_text(encoding="utf-8"))["status"] == "stopped"
    with wave.open(str(result.wav_path), "rb") as handle:
        assert handle.getnframes() == 13230
        assert handle.getframerate() == 44100
        assert handle.getnchannels() == 1
    capture.discard()
    assert not result.wav_path.exists()
    assert not result.manifest_path.exists()
    assert capture.state == CaptureState.IDLE


def test_stop_requires_active_session(tmp_path: Path) -> None:
    from recorder.errors import RecorderError

    capture = AudioCapture(tmp_path)
    try:
        capture.stop()
    except RecorderError as error:
        assert error.code == "capture_not_active"
    else:
        raise AssertionError("stop() should fail when idle")
    capture.discard()
    assert capture.state == CaptureState.IDLE


def test_async_error_pauses_and_stops_stream(tmp_path: Path) -> None:
    from recorder.errors import RecorderError

    capture, stream = make_recording_capture(tmp_path)
    capture.feed_test_block(block(100, 1000))
    with capture._lock:  # noqa: SLF001
        capture._errors.append(RecorderError("device lost", code="audio_device"))  # noqa: SLF001
        capture._state = CaptureState.ERROR  # noqa: SLF001
    error = capture.take_error()
    assert error is not None and error.code == "audio_device"
    assert capture.state == CaptureState.PAUSED
    assert stream.stops == 1
    assert capture.take_error() is None
    capture.discard()


def test_level_snapshot_tracks_peak_and_clipping(tmp_path: Path) -> None:
    capture, _stream = make_recording_capture(tmp_path)
    capture.feed_test_block(block(100, 32767))
    level, raw_peak, overload = capture.level_snapshot()
    assert 0.0 < level <= 1.0
    assert raw_peak >= 0.99
    assert overload is True
    capture.discard()


def test_list_input_devices_rescan_reinitializes_portaudio(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakePortAudio:
        _initialized = 1

        def __init__(self) -> None:
            self.calls: list[str] = []

        def _terminate(self) -> None:
            self.calls.append("terminate")
            self._initialized -= 1

        def _initialize(self) -> None:
            self.calls.append("initialize")
            self._initialized += 1

        def query_hostapis(self) -> list[dict[str, object]]:
            self.calls.append("hostapis")
            return [{"name": "Windows WASAPI", "default_input_device": 0}]

        def query_devices(self) -> list[dict[str, object]]:
            self.calls.append("devices")
            return [
                {
                    "name": "耳机 (Newmine)",
                    "hostapi": 0,
                    "max_input_channels": 2,
                    "default_samplerate": 48000.0,
                }
            ]

    fake = FakePortAudio()
    monkeypatch.setattr(capture_module, "_sounddevice", lambda: fake)
    devices = list_input_devices(rescan=True)
    assert [device.name for device in devices] == ["耳机 (Newmine)"]
    assert devices[0].is_default is True
    assert fake.calls[:2] == ["terminate", "initialize"]
    assert fake.calls[2:] == ["hostapis", "devices"]
