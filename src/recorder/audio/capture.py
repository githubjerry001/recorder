"""WASAPI microphone capture with rolling waveform metrics and WAV session caching."""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import uuid
import wave
from collections import deque
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np

from recorder.errors import AudioDeviceError, RecorderError

LOGGER = logging.getLogger(__name__)


def _sounddevice() -> Any:
    """Import PortAudio bindings only when a device operation actually needs them."""

    import sounddevice as sd

    return sd


class CaptureState(StrEnum):
    """Lifecycle of the current capture session."""

    IDLE = "idle"
    RECORDING = "recording"
    PAUSED = "paused"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class AudioDevice:
    """A WASAPI input endpoint exposed by PortAudio."""

    index: int
    name: str
    hostapi: str
    default_samplerate: float
    max_input_channels: int
    is_default: bool = False


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Finished capture files and the actual recorded format used for encoding."""

    session_id: str
    wav_path: Path
    manifest_path: Path
    duration: float
    sample_rate: int
    channels: int
    frames: int


def list_input_devices(*, rescan: bool = False) -> list[AudioDevice]:
    """Enumerate WASAPI input endpoints; ``rescan`` refreshes PortAudio's device table.

    PortAudio caches its endpoint list at initialization. Bluetooth headsets that arrive
    after the application opened are only visible after PortAudio is restarted. Callers
    must pass ``rescan=True`` only when no input stream is active.
    """

    sd = _sounddevice()
    if rescan:
        try:
            if getattr(sd, "_initialized", 0) > 0:
                sd._terminate()
            sd._initialize()
        except Exception as error:
            LOGGER.warning("portaudio_rescan_failed error=%s", type(error).__name__)
    try:
        hostapis = list(sd.query_hostapis())
        devices = list(sd.query_devices())
    except Exception as error:
        LOGGER.warning("audio_device_enumeration_failed error=%s", type(error).__name__)
        return []
    wasapi_indices = {
        index
        for index, hostapi in enumerate(hostapis)
        if "wasapi" in str(hostapi.get("name", "")).casefold()
    }
    if not wasapi_indices:
        return []
    default_indices: set[int] = set()
    for index in wasapi_indices:
        default_device = hostapis[index].get("default_input_device")
        if isinstance(default_device, (int, np.integer)) and int(default_device) >= 0:
            default_indices.add(int(default_device))
    if not default_indices:
        try:
            default_pair = sd.default.device
            default_input = default_pair[0] if isinstance(default_pair, (tuple, list)) else default_pair
            if isinstance(default_input, (int, np.integer)) and int(default_input) in {
                i for i, device in enumerate(devices) if int(device.get("hostapi", -1)) in wasapi_indices
            }:
                default_indices.add(int(default_input))
        except (TypeError, IndexError, sd.PortAudioError):
            pass
    result: list[AudioDevice] = []
    for index, device in enumerate(devices):
        hostapi_index = int(device.get("hostapi", -1))
        if hostapi_index not in wasapi_indices or int(device.get("max_input_channels", 0)) < 1:
            continue
        result.append(
            AudioDevice(
                index=index,
                name=str(device.get("name", f"麦克风 {index}")).strip(),
                hostapi=str(hostapis[hostapi_index].get("name", "WASAPI")),
                default_samplerate=float(device.get("default_samplerate", 48000) or 48000),
                max_input_channels=int(device.get("max_input_channels", 1)),
                is_default=index in default_indices,
            )
        )
    result.sort(key=lambda item: (not item.is_default, item.name.casefold()))
    return result


def select_input_device(devices: list[AudioDevice], preferred_name: str | None = None) -> AudioDevice | None:
    """Prefer the saved endpoint by name, then the WASAPI default, then the first endpoint."""

    if preferred_name:
        for device in devices:
            if device.name == preferred_name:
                return device
    for device in devices:
        if device.is_default:
            return device
    return devices[0] if devices else None


class AudioCapture:
    """Owns one sounddevice input stream and writes the active parts of a single WAV file."""

    def __init__(self, cache_dir: str | Path, *, peaks_per_second: int = 10) -> None:
        self.cache_dir = Path(cache_dir)
        self.peaks_per_second = max(1, peaks_per_second)
        self._lock = threading.RLock()
        self._state = CaptureState.IDLE
        self._stream: Any = None
        self._wav_file: BinaryIO | None = None
        self._writer: wave.Wave_write | None = None
        self._session_id = ""
        self._wav_path: Path | None = None
        self._manifest_path: Path | None = None
        self._device: AudioDevice | None = None
        self._samplerate = 44100
        self._channels = 1
        self._noise_reduction = False
        self._started_at_local: datetime | None = None
        self._frames = 0
        self._peaks: deque[float] = deque()
        self._bucket_peak = 0.0
        self._bucket_frames = 0
        self._bucket_capacity = 4410
        self._level = 0.0
        self._raw_peak = 0.0
        self._input_overflow = False
        self._errors: deque[RecorderError] = deque()

    @property
    def state(self) -> CaptureState:
        """Current capture state, safe to read from the UI thread."""

        with self._lock:
            return self._state

    @property
    def session_id(self) -> str:
        """Identifier for the active cache session, or an empty string when idle."""

        with self._lock:
            return self._session_id

    @property
    def duration_seconds(self) -> float:
        """Active recorded duration, excluding paused intervals."""

        with self._lock:
            return self._frames / self._samplerate if self._samplerate > 0 else 0.0

    @property
    def device(self) -> AudioDevice | None:
        """Endpoint used by the current or most recent session."""

        return self._device

    @property
    def sample_rate(self) -> int:
        """Actual WAV sample rate selected for the session."""

        with self._lock:
            return self._samplerate

    @property
    def channels(self) -> int:
        """Actual WAV channel count selected for the session."""

        with self._lock:
            return self._channels

    @property
    def input_overflow(self) -> bool:
        """Whether PortAudio reported dropped input frames in this session."""

        with self._lock:
            return self._input_overflow

    def _choose_format(self, device: AudioDevice) -> tuple[int, int]:
        sd = _sounddevice()
        candidates: list[tuple[int, int]] = [(44100, 1)]
        native_rate = int(round(device.default_samplerate)) or 48000
        native_channels = max(1, min(2, device.max_input_channels))
        if (native_rate, native_channels) not in candidates:
            candidates.append((native_rate, native_channels))
        if (native_rate, 1) not in candidates:
            candidates.append((native_rate, 1))
        for samplerate, channels in candidates:
            try:
                sd.check_input_settings(device=device.index, samplerate=samplerate, channels=channels, dtype="int16")
                return samplerate, channels
            except (sd.PortAudioError, ValueError):
                continue
        raise AudioDeviceError(
            "无法以可用格式打开所选麦克风。请检查麦克风是否被其他应用独占。",
            permission_denied=True,
        )

    def start(
        self,
        device_index: int | None = None,
        *,
        noise_reduction: bool = False,
    ) -> None:
        """Open a WASAPI stream, create the cache files and start capturing immediately."""

        with self._lock:
            if self._state != CaptureState.IDLE:
                raise RecorderError("当前已有录音会话。", code="capture_active")
            devices = list_input_devices()
            device = next((item for item in devices if item.index == device_index), None)
            if device is None:
                device = select_input_device(devices)
            if device is None:
                raise AudioDeviceError(
                    "未发现可用的 WASAPI 麦克风。请连接麦克风并允许应用访问麦克风。",
                    permission_denied=True,
                )
            samplerate, channels = self._choose_format(device)
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            session_id = str(uuid.uuid4())
            wav_path = self.cache_dir / f"{session_id}.wav"
            manifest_path = self.cache_dir / f"{session_id}.session.json"
            wav_file: BinaryIO | None = None
            writer: wave.Wave_write | None = None
            stream: Any = None
            try:
                wav_file = open(wav_path, "wb", buffering=0)  # noqa: SIM115 - held for the capture lifetime
                writer = wave.open(wav_file, "wb")  # noqa: SIM115 - closed explicitly with the capture session
                writer.setnchannels(channels)
                writer.setsampwidth(2)
                writer.setframerate(samplerate)
                self._session_id = session_id
                self._wav_path = wav_path
                self._manifest_path = manifest_path
                self._device = device
                self._samplerate = samplerate
                self._channels = channels
                self._noise_reduction = bool(noise_reduction)
                self._started_at_local = datetime.now().astimezone()
                self._frames = 0
                self._peaks.clear()
                self._bucket_peak = 0.0
                self._bucket_frames = 0
                self._bucket_capacity = max(1, samplerate // self.peaks_per_second)
                self._level = 0.0
                self._raw_peak = 0.0
                self._input_overflow = False
                self._errors.clear()
                self._wav_file = wav_file
                self._writer = writer
                stream = _sounddevice().InputStream(
                    device=device.index,
                    channels=channels,
                    samplerate=samplerate,
                    dtype="int16",
                    callback=self._callback,
                    finished_callback=self._stream_finished,
                )
                self._stream = stream
                self._state = CaptureState.RECORDING
                stream.start()
            except Exception as error:
                self._state = CaptureState.IDLE
                self._stream = None
                for resource in (stream, writer, wav_file):
                    if resource is not None:
                        with suppress(Exception):
                            resource.close()
                self._wav_file = None
                self._writer = None
                wav_path.unlink(missing_ok=True)
                manifest_path.unlink(missing_ok=True)
                self._session_id = ""
                if isinstance(error, AudioDeviceError):
                    raise
                LOGGER.warning("capture_start_failed device=%s error=%s", device.name, type(error).__name__)
                raise AudioDeviceError(
                    "无法打开麦克风。请检查系统麦克风权限，并确认设备未被其他应用占用。",
                    permission_denied=True,
                ) from error
            self._save_manifest_locked("recording")
            LOGGER.info(
                "capture_started session_id=%s device=%s device_index=%s samplerate=%s channels=%s noise_reduction=%s",
                session_id,
                device.name,
                device.index,
                samplerate,
                channels,
                noise_reduction,
            )

    def _callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        del time_info
        with self._lock:
            if self._state != CaptureState.RECORDING or self._writer is None:
                return
            if status:
                try:
                    if getattr(status, "input_overflow", False):
                        self._input_overflow = True
                except Exception:  # noqa: BLE001 - status flags are diagnostics only
                    pass
            try:
                self._writer.writeframes(indata.tobytes())
            except Exception:  # noqa: BLE001 - callback must report errors to the UI thread
                LOGGER.exception("capture_write_failed session_id=%s", self._session_id)
                self._errors.append(RecorderError("写入录音缓存失败，已暂停录音。", code="cache_write_failed"))
                self._state = CaptureState.ERROR
                return
            try:
                samples = np.asarray(indata, dtype=np.float32) / 32768.0
                if samples.size:
                    chunk_peak = float(np.abs(samples).max())
                    self._raw_peak = chunk_peak
                    self._level = self._level * 0.55 + chunk_peak * 0.45
                self._frames += int(frames)
                offset = 0
                while offset < int(frames):
                    take = min(self._bucket_capacity - self._bucket_frames, int(frames) - offset)
                    block = samples[offset : offset + take]
                    block_peak = float(np.abs(block).max()) if block.size else 0.0
                    self._bucket_peak = max(self._bucket_peak, block_peak)
                    self._bucket_frames += take
                    offset += take
                    if self._bucket_frames >= self._bucket_capacity:
                        self._peaks.append(min(1.0, self._bucket_peak))
                        self._bucket_frames = 0
                        self._bucket_peak = 0.0
            except Exception:  # noqa: BLE001 - metering must never stop the audio writer
                LOGGER.exception("capture_metering_failed session_id=%s", self._session_id)

    def _stream_finished(self) -> None:
        with self._lock:
            if self._state == CaptureState.RECORDING:
                LOGGER.warning("capture_stream_finished_unexpectedly session_id=%s", self._session_id)
                self._errors.append(
                    AudioDeviceError("麦克风连接已中断，录音已暂停。请重新连接设备后继续录音。")
                )
                self._state = CaptureState.ERROR

    def _flush_bucket_locked(self) -> None:
        if self._bucket_frames > 0:
            self._peaks.append(min(1.0, self._bucket_peak))
            self._bucket_frames = 0
            self._bucket_peak = 0.0

    def feed_test_block(self, indata: np.ndarray) -> None:
        """Inject a PCM block in tests without opening a real audio device."""

        with self._lock:
            if self._state == CaptureState.RECORDING:
                self._callback(np.asarray(indata, dtype=np.int16), int(indata.shape[0]), None, None)

    def set_noise_reduction(self, enabled: bool) -> None:
        """Update the saved-session flag before the user stops recording."""

        with self._lock:
            self._noise_reduction = bool(enabled)
            if self._state in {CaptureState.RECORDING, CaptureState.PAUSED, CaptureState.ERROR}:
                self._save_manifest_locked("recording" if self._state == CaptureState.RECORDING else "paused")

    def pause(self) -> None:
        """Stop consuming input while keeping the WAV and stream ready to resume."""

        stream: Any = None
        session_id = ""
        with self._lock:
            if self._state not in {CaptureState.RECORDING, CaptureState.ERROR}:
                return
            self._flush_bucket_locked()
            self._state = CaptureState.PAUSED
            stream = self._stream
            session_id = self._session_id
            self._save_manifest_locked("paused")
        # Never hold the callback lock while PortAudio waits for its callback thread to finish.
        if stream is not None:
            try:
                stream.stop()
            except Exception:  # noqa: BLE001 - keep cached data even if device disappeared
                LOGGER.warning("capture_pause_stream_stop_failed session_id=%s", session_id)

    def resume(self) -> None:
        """Resume appending to the same WAV after a normal pause."""

        stream: Any = None
        session_id = ""
        with self._lock:
            if self._state != CaptureState.PAUSED:
                raise RecorderError("当前录音状态无法继续。", code="capture_not_paused")
            stream = self._stream
            if stream is None:
                raise AudioDeviceError("麦克风不可用，无法继续录音。")
            self._state = CaptureState.RECORDING
            session_id = self._session_id
            self._save_manifest_locked("recording")
        try:
            stream.start()
        except Exception as error:
            with self._lock:
                if self._state == CaptureState.RECORDING:
                    self._state = CaptureState.PAUSED
                    self._save_manifest_locked("paused")
            raise AudioDeviceError(
                "无法继续录音，麦克风可能已断开或被占用。请重新连接设备后重试。"
            ) from error
        LOGGER.info("capture_resumed session_id=%s", session_id)

    def stop(self) -> CaptureResult:
        """Close the stream and WAV writer, returning durable cache locations and active duration."""

        error_while_closing = False
        with self._lock:
            if self._state == CaptureState.IDLE or not self._session_id:
                raise RecorderError("当前没有可停止的录音。", code="capture_not_active")
            self._flush_bucket_locked()
            self._state = CaptureState.IDLE
            stream, self._stream = self._stream, None
            writer, self._writer = self._writer, None
            wav_file, self._wav_file = self._wav_file, None
            session_id = self._session_id
            wav_path = self._wav_path
            manifest_path = self._manifest_path
            device = self._device
            frames = self._frames
            samplerate = self._samplerate
            channels = self._channels
            if wav_path is not None and manifest_path is not None and device is not None:
                self._save_manifest_locked("stopped")
        # Closing the stream can wait for the audio callback; callbacks only need the lock briefly,
        # so it must be released before entering PortAudio here.
        if stream is not None:
            try:
                stream.stop()
            except Exception:  # noqa: BLE001 - a disconnected endpoint should not lose the cache
                LOGGER.warning("capture_stop_stream_failed session_id=%s", session_id)
            try:
                stream.close()
            except Exception:  # noqa: BLE001 - closing a lost endpoint is best effort
                LOGGER.warning("capture_close_stream_failed session_id=%s", session_id)
        if writer is not None:
            try:
                writer.close()
            except Exception:  # noqa: BLE001 - retain bytes already written to the unbuffered file
                LOGGER.exception("capture_wave_close_failed session_id=%s", session_id)
                error_while_closing = True
        if wav_file is not None:
            try:
                wav_file.close()
            except OSError:
                LOGGER.warning("capture_cache_close_failed session_id=%s", session_id)
                error_while_closing = True
        if wav_path is None or manifest_path is None or device is None:
            raise RecorderError("录音会话状态不完整，无法保存。", code="capture_state_invalid")
        if error_while_closing:
            LOGGER.warning("capture_writer_closed_with_errors session_id=%s", session_id)
        duration = frames / samplerate if samplerate > 0 else 0.0
        result = CaptureResult(
            session_id=session_id,
            wav_path=wav_path,
            manifest_path=manifest_path,
            duration=duration,
            sample_rate=samplerate,
            channels=channels,
            frames=frames,
        )
        LOGGER.info(
            "capture_stopped session_id=%s duration=%.3f frames=%s",
            result.session_id,
            duration,
            result.frames,
        )
        return result

    def discard(self) -> None:
        """Stop the stream and delete all files belonging to the active cache session."""

        with self._lock:
            active = self._state != CaptureState.IDLE and bool(self._session_id)
        if active:
            with suppress(RecorderError):
                self.stop()
        with self._lock:
            wav_path = self._wav_path
            manifest_path = self._manifest_path
            self._reset_session_locked()
        if wav_path is not None:
            wav_path.unlink(missing_ok=True)
        if manifest_path is not None:
            manifest_path.unlink(missing_ok=True)

    def _reset_session_locked(self) -> None:
        self._state = CaptureState.IDLE
        self._stream = None
        self._writer = None
        self._wav_file = None
        self._session_id = ""
        self._wav_path = None
        self._manifest_path = None
        self._device = None
        self._started_at_local = None
        self._frames = 0
        self._peaks.clear()
        self._bucket_peak = 0.0
        self._bucket_frames = 0
        self._level = 0.0
        self._raw_peak = 0.0
        self._input_overflow = False

    def live_peaks(self) -> np.ndarray:
        """Return a snapshot of all recorded peak buckets for the live waveform widget."""

        with self._lock:
            return np.asarray(self._peaks.copy(), dtype=np.float32)

    def level_snapshot(self) -> tuple[float, float, bool]:
        """Return smoothed level, latest raw peak and clipping status for the input meter."""

        with self._lock:
            return (max(0.0, min(1.0, self._level)), max(0.0, min(1.0, self._raw_peak)), self._raw_peak >= 0.98)

    def take_error(self) -> RecorderError | None:
        """Return the next asynchronous capture error and stop the failed stream for a safe pause."""

        stream: Any = None
        session_id = ""
        with self._lock:
            error = self._errors.popleft() if self._errors else None
            if error is not None and self._state == CaptureState.ERROR:
                self._flush_bucket_locked()
                stream = self._stream
                self._state = CaptureState.PAUSED
                session_id = self._session_id
                self._save_manifest_locked("paused_after_error")
        if stream is not None:
            try:
                stream.stop()
            except Exception:  # noqa: BLE001 - error is already being reported
                LOGGER.warning("capture_error_stream_stop_failed session_id=%s", session_id)
        return error

    def _manifest_payload_locked(self, status: str) -> dict[str, Any]:
        assert self._device is not None
        assert self._wav_path is not None
        assert self._started_at_local is not None
        return {
            "version": 1,
            "session_id": self._session_id,
            "status": status,
            "wav_file": self._wav_path.name,
            "created_at_local": self._started_at_local.isoformat(),
            "duration": self._frames / self._samplerate if self._samplerate > 0 else 0.0,
            "frames": self._frames,
            "sample_rate": self._samplerate,
            "channels": self._channels,
            "device_name": self._device.name,
            "noise_reduction": self._noise_reduction,
        }

    def _save_manifest_locked(self, status: str) -> None:
        if self._manifest_path is None or self._wav_path is None or self._device is None:
            return
        payload = self._manifest_payload_locked(status)
        temporary = self._manifest_path.with_name(f".{self._manifest_path.name}.tmp")
        try:
            self._manifest_path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, self._manifest_path)
        except OSError:
            LOGGER.exception("capture_manifest_write_failed session_id=%s", self._session_id)
        finally:
            temporary.unlink(missing_ok=True)


def pcm_peak_level(indata: np.ndarray) -> float:
    """Calculate the peak of an int16 block normalized to 0..1 for tests and diagnostics."""

    if indata.size == 0:
        return 0.0
    return min(1.0, abs(float(np.abs(indata.astype(np.float32)).max())) / 32768.0)


def db_to_ratio(decibels: float) -> float:
    """Convert a negative dBFS value to linear amplitude."""

    return min(1.0, max(0.0, 10.0 ** (decibels / 20.0))) if math.isfinite(decibels) else 0.0
