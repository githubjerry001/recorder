"""Transcription cache, status, progress and failure tests with a fake local model."""

from __future__ import annotations

import sys
import threading
import types
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.errors import RecorderError, TranscriptionError
from recorder.models import TranscriptStatus
from recorder.services.settings import AppSettings
from recorder.services.transcribe import TranscriptionService, incomplete_model_bytes
from tests.helpers import create_finalized_recording


class FakeInfo:
    language = "zh"


class FakeSegment:
    def __init__(self, start: float, end: float, text: str) -> None:
        self.start = start
        self.end = end
        self.text = text


class FakeWhisperModel:
    calls: list[dict[str, Any]] = []
    fail = False

    def __init__(self, model_name: str, **kwargs: Any) -> None:
        self.model_name = model_name
        self.kwargs = kwargs

    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Any, FakeInfo]:
        FakeWhisperModel.calls.append({"audio": audio, "model": self.model_name, **kwargs})
        if FakeWhisperModel.fail:
            raise RuntimeError("model failed")
        segments = [
            FakeSegment(0.0, 0.6, "  第一句话 "),
            FakeSegment(0.8, 1.4, ""),
            FakeSegment(1.4, 2.0, "第二句话"),
        ]
        return iter(segments), FakeInfo()


def install_fake_model(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeWhisperModel.calls = []
    FakeWhisperModel.fail = False
    module = types.ModuleType("faster_whisper")
    module.WhisperModel = FakeWhisperModel  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)


def make_service(tmp_path: Path, ffmpeg: FFmpeg) -> tuple[TranscriptionService, Database, str, AppSettings]:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(tmp_path, database, ffmpeg, seconds=2.0, name="转录对象")
    settings = AppSettings(transcription_language="zh", transcription_model="tiny")
    service = TranscriptionService(database, ffmpeg, tmp_path / "Cache" / "transcribe", tmp_path / "Models")
    return service, database, recording.id, settings


def test_incomplete_model_bytes_reports_partial_downloads(tmp_path: Path) -> None:
    models = tmp_path / "Models"
    assert incomplete_model_bytes(models) == 0
    (models / "blobs").mkdir(parents=True)
    (models / "blobs" / "model.incomplete").write_bytes(b"a" * 10)
    (models / "blobs" / "other.incomplete").write_bytes(b"b" * 5)
    (models / "blobs" / "model.bin").write_bytes(b"c" * 100)
    assert incomplete_model_bytes(models) == 15


def test_transcribe_persists_segments_and_reuses_cache(tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, settings = make_service(tmp_path, ffmpeg)
    progress: list[float] = []
    result = service.transcribe(recording_id, settings, progress_callback=progress.append)
    assert [segment.text for segment in result.segments] == ["第一句话", "第二句话"]
    assert result.language == "zh" and result.progress == 1.0
    assert progress and progress[-1] == 1.0
    assert len(FakeWhisperModel.calls) == 1
    assert FakeWhisperModel.calls[0]["language"] == "zh"
    assert FakeWhisperModel.calls[0]["model"] == "tiny"
    assert FakeWhisperModel.calls[0]["vad_filter"] is False
    assert FakeWhisperModel.calls[0]["condition_on_previous_text"] is False
    assert "简体中文" in FakeWhisperModel.calls[0]["initial_prompt"]
    assert isinstance(FakeWhisperModel.calls[0]["audio"], np.ndarray)
    assert FakeWhisperModel.calls[0]["audio"].dtype == np.float32
    assert FakeWhisperModel.calls[0]["audio"].size > 1000
    updated = database.get_recording(recording_id)
    assert updated is not None
    assert updated.transcript_status == TranscriptStatus.SUCCESS
    assert [segment.text for segment in updated.segments] == ["第一句话", "第二句话"]
    assert updated.segments[0].start_time == 0.0 and updated.segments[1].end_time == 2.0
    cached = service.transcribe(recording_id, settings, progress_callback=progress.append)
    assert len(FakeWhisperModel.calls) == 1
    assert [segment.text for segment in cached.segments] == ["第一句话", "第二句话"]
    service.transcribe(recording_id, settings, force=True)
    assert len(FakeWhisperModel.calls) == 2
    assert not list(service.cache_dir.glob("*.wav"))


def test_failed_transcription_sets_failed_status_and_preserves_previous_cache(
    tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, settings = make_service(tmp_path, ffmpeg)
    service.transcribe(recording_id, settings)
    previous = database.get_recording(recording_id)
    assert previous is not None and previous.transcript
    FakeWhisperModel.fail = True
    with pytest.raises(TranscriptionError):
        service.transcribe(recording_id, settings, force=True)
    failed = database.get_recording(recording_id)
    assert failed is not None
    assert failed.transcript_status == TranscriptStatus.FAILED
    assert failed.transcript == previous.transcript
    assert not list(service.cache_dir.glob("*.wav"))


def test_cantonese_uses_supported_zh_token_with_cantonese_prompt(
    tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, _settings = make_service(tmp_path, ffmpeg)
    settings = AppSettings(transcription_language="yue", transcription_model="small")
    service.transcribe(recording_id, settings)
    call = FakeWhisperModel.calls[0]
    # tiny/base/small do not have the 100th "yue" token; passing it returns zero segments.
    assert call["language"] == "zh"
    assert call["model"] == "small"
    assert "廣東話" in call["initial_prompt"] and "粵語口語" in call["initial_prompt"]
    assert "唔該" in call["initial_prompt"] and "而家" in call["initial_prompt"]
    assert "普通话" not in call["initial_prompt"]
    updated = database.get_recording(recording_id)
    assert updated is not None and updated.transcript_status == TranscriptStatus.SUCCESS
    assert len(updated.segments) == 2


def test_cancelled_transcription_does_not_mark_failed(
    tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, settings = make_service(tmp_path, ffmpeg)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(RecorderError) as caught:
        service.transcribe(recording_id, settings, cancel_event=cancel)
    assert caught.value.code == "transcription_cancelled"
    recording = database.get_recording(recording_id)
    assert recording is not None and recording.transcript_status == TranscriptStatus.NONE
    assert len(FakeWhisperModel.calls) == 0


def test_missing_source_marks_failed_and_raises(tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, settings = make_service(tmp_path, ffmpeg)
    recording = database.get_recording(recording_id)
    assert recording is not None
    Path(recording.file_path).unlink()
    with pytest.raises(TranscriptionError):
        service.transcribe(recording_id, settings)
    failed = database.get_recording(recording_id)
    assert failed is not None and failed.transcript_status == TranscriptStatus.FAILED
    assert len(FakeWhisperModel.calls) == 0


def test_model_cache_detection_checks_nested_model_bin(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    service = TranscriptionService(Database(tmp_path / "db.sqlite"), ffmpeg, tmp_path / "cache", tmp_path / "Models")
    assert service.is_model_cached("small") is False
    model_dir = tmp_path / "Models" / "models--Systran--faster-whisper-small" / "snapshots" / "abc"
    model_dir.mkdir(parents=True)
    (model_dir / "model.bin").write_bytes(b"weights")
    assert service.is_model_cached("small") is True
    assert service.is_model_cached("tiny") is False


def test_silent_success_with_empty_segments(tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch) -> None:
    install_fake_model(monkeypatch)
    service, database, recording_id, settings = make_service(tmp_path, ffmpeg)
    original = service.transcribe

    class EmptyModel(FakeWhisperModel):
        def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Any, FakeInfo]:
            return iter([]), FakeInfo()

    module = sys.modules["faster_whisper"]
    module.WhisperModel = EmptyModel  # type: ignore[attr-defined]
    result = original(recording_id, settings)
    assert result.segments == []
    recording = database.get_recording(recording_id)
    assert recording is not None
    assert recording.transcript_status == TranscriptStatus.SUCCESS
    assert recording.transcript == "[]"
