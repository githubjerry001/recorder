"""Local offline transcription using faster-whisper with cached, timed segments."""

from __future__ import annotations

import logging
import os
import threading
import uuid
import wave
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.errors import RecorderError, RecordingNotFoundError, TranscriptionError
from recorder.models import Recording, TranscriptSegment, TranscriptStatus, serialize_transcript
from recorder.services.settings import AppSettings

LOGGER = logging.getLogger(__name__)


def read_16k_mono_samples(path: str | Path) -> np.ndarray:
    """Read the decoder's 16 kHz mono PCM16 WAV into normalized float32 samples."""

    with wave.open(str(path), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2 or handle.getframerate() != 16000:
            raise TranscriptionError("转录用音频不是 16 kHz 单声道 PCM。")
        raw = handle.readframes(handle.getnframes())
    if not raw:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    """Output of a completed local transcription task."""

    segments: list[TranscriptSegment]
    language: str
    progress: float


def incomplete_model_bytes(models_dir: str | Path) -> int:
    """Return the total bytes currently downloading inside Hugging Face cache files."""

    root = Path(models_dir)
    if not root.is_dir():
        return 0
    try:
        return sum(item.stat().st_size for item in root.rglob("*.incomplete") if item.is_file())
    except OSError:
        return 0


class TranscriptionService:
    """Decode to 16 kHz WAV, run faster-whisper locally, and persist JSON segments and status."""

    def __init__(self, database: Database, ffmpeg: FFmpeg, cache_dir: str | Path, models_dir: str | Path) -> None:
        self.database = database
        self.ffmpeg = ffmpeg
        self.cache_dir = Path(cache_dir)
        self.models_dir = Path(models_dir)

    def is_model_cached(self, model_name: str) -> bool:
        """Check whether the chosen CTranslate2 model already exists under our local models directory."""

        if not self.models_dir.is_dir():
            return False
        for directory in self.models_dir.iterdir():
            if not directory.is_dir() or model_name not in directory.name:
                continue
            if any(directory.glob("model.bin")):
                return True
            if any(directory.glob("**/model.bin")):
                return True
        return False

    def transcribe(
        self,
        recording_id: str,
        settings: AppSettings,
        *,
        progress_callback: Callable[[float], None] | None = None,
        cancel_event: threading.Event | None = None,
        force: bool = False,
    ) -> TranscriptionResult:
        """Transcribe and cache one recording, returning cached segments unless ``force`` is true."""

        recording = self.database.get_recording(recording_id)
        if recording is None:
            raise RecordingNotFoundError(recording_id)
        if not force and recording.transcript_state == TranscriptStatus.SUCCESS and recording.transcript is not None:
            return TranscriptionResult(recording.segments, settings.transcription_language, 1.0)
        source = Path(recording.file_path)
        if not source.is_file():
            self.database.update_recording(
                Recording(
                    id=recording.id,
                    file_path=recording.file_path,
                    display_name=recording.display_name,
                    created_at=recording.created_at,
                    duration=recording.duration,
                    file_size=recording.file_size,
                    format=recording.format,
                    transcript=recording.transcript,
                    transcript_status=int(TranscriptStatus.FAILED),
                )
            )
            raise TranscriptionError("录音文件不存在，无法转录。")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)
        wav_path = self.cache_dir / f"transcribe-{uuid.uuid4().hex}.wav"
        temporary_result: list[TranscriptSegment] = []
        detected_language = "unknown"
        try:
            self.ffmpeg.decode_for_transcription(source, wav_path)
            if cancel_event is not None and cancel_event.is_set():
                raise RecorderError("已取消转录。", code="transcription_cancelled")
            # Keep Hugging Face's xet log/cache beside our models directory. In addition to isolation,
            # this avoids access failures when the user's roaming cache is unavailable.
            self.models_dir.mkdir(parents=True, exist_ok=True)
            os.environ.setdefault("HF_HOME", str(self.models_dir / ".hf"))
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            try:
                from faster_whisper import WhisperModel
            except ImportError as error:
                raise TranscriptionError("本地转录组件未安装，请重新安装应用。") from error
            try:
                model = WhisperModel(
                    settings.transcription_model,
                    device="cpu",
                    compute_type="int8",
                    download_root=str(self.models_dir),
                )
                language = None if settings.transcription_language == "auto" else settings.transcription_language
                # Whisper's zh token may emit Traditional Chinese; when the user explicitly
                # selects "简体中文", steer decoding with a Simplified-Chinese Mandarin prompt.
                initial_prompt = (
                    "以下是普通话的句子，请使用简体中文。" if language == "zh" else None
                )
                # faster-whisper accepts a float32 16 kHz mono array directly. Passing decoded
                # samples avoids decoding the file a second time through PyAV, whose keyword
                # arguments can drift between PyAV releases.
                audio_samples = read_16k_mono_samples(wav_path)
                if cancel_event is not None and cancel_event.is_set():
                    raise RecorderError("已取消转录。", code="transcription_cancelled")
                raw_segments, info = model.transcribe(
                    audio_samples,
                    language=language,
                    beam_size=5,
                    vad_filter=True,
                    initial_prompt=initial_prompt,
                )
                detected_language = str(getattr(info, "language", language or "unknown"))
                duration = max(0.001, float(recording.duration))
                for raw in raw_segments:
                    if cancel_event is not None and cancel_event.is_set():
                        raise RecorderError("已取消转录。", code="transcription_cancelled")
                    text = str(getattr(raw, "text", "")).strip()
                    if not text:
                        continue
                    start = max(0.0, float(raw.start))
                    end = max(start, float(raw.end))
                    temporary_result.append(TranscriptSegment(start_time=start, end_time=end, text=text))
                    if progress_callback is not None:
                        progress_callback(min(1.0, max(0.0, end / duration)))
            except RecorderError:
                raise
            except Exception as error:
                LOGGER.warning("transcription_failed recording_id=%s error=%s", recording_id, type(error).__name__)
                raise TranscriptionError(
                    "本地转录失败。首次使用需联网下载模型；请检查网络后重试。"
                ) from error
            if cancel_event is not None and cancel_event.is_set():
                raise RecorderError("已取消转录。", code="transcription_cancelled")
            temporary_result.sort(key=lambda item: item.start_time)
            serialized = serialize_transcript(temporary_result)
            updated = Recording(
                id=recording.id,
                file_path=recording.file_path,
                display_name=recording.display_name,
                created_at=recording.created_at,
                duration=recording.duration,
                file_size=recording.file_size,
                format=recording.format,
                transcript=serialized,
                transcript_status=int(TranscriptStatus.SUCCESS),
            )
            self.database.update_recording(updated)
            if progress_callback is not None:
                progress_callback(1.0)
            LOGGER.info(
                "transcription_completed recording_id=%s segments=%s language=%s",
                recording_id,
                len(temporary_result),
                detected_language,
            )
            return TranscriptionResult(temporary_result, detected_language, 1.0)
        except RecorderError as error:
            if error.code == "transcription_cancelled":
                LOGGER.info("transcription_cancelled recording_id=%s", recording_id)
                raise
            self._mark_failed(recording)
            raise
        except Exception as error:
            self._mark_failed(recording)
            LOGGER.warning("transcription_setup_failed recording_id=%s error=%s", recording_id, type(error).__name__)
            if isinstance(error, TranscriptionError):
                raise
            raise TranscriptionError("本地转录失败，请稍后重试。") from error
        finally:
            wav_path.unlink(missing_ok=True)

    def _mark_failed(self, recording: Recording) -> None:
        try:
            self.database.update_recording(
                Recording(
                    id=recording.id,
                    file_path=recording.file_path,
                    display_name=recording.display_name,
                    created_at=recording.created_at,
                    duration=recording.duration,
                    file_size=recording.file_size,
                    format=recording.format,
                    transcript=recording.transcript,
                    transcript_status=int(TranscriptStatus.FAILED),
                )
            )
        except Exception:
            LOGGER.exception("transcription_status_update_failed recording_id=%s", recording.id)
