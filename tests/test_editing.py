"""Trim, backup, undo and metadata consistency integration tests."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.errors import RecorderError
from recorder.models import TranscriptSegment, TranscriptStatus, serialize_transcript
from recorder.services.editing import ClipService
from tests.helpers import create_finalized_recording


def setup_clip(tmp_path: Path, ffmpeg: FFmpeg) -> tuple[ClipService, Database, str]:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(
        tmp_path,
        database,
        ffmpeg,
        seconds=3.0,
        markers=[(0.5, "前"), (1.0, "中"), (2.5, "后")],
        name="剪辑对象",
    )
    transcript = serialize_transcript(
        [TranscriptSegment(start_time=0.5, end_time=1.0, text="旧转录")]
    )
    with_transcript = replace(
        recording,
        transcript=transcript,
        transcript_status=int(TranscriptStatus.SUCCESS),
    )
    database.update_recording(with_transcript)
    service = ClipService(database, ffmpeg, tmp_path / "Backups")
    return service, database, recording.id


def test_trim_keeps_interval_shifts_markers_and_clears_transcript(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    service, database, recording_id = setup_clip(tmp_path, ffmpeg)
    original = database.get_recording(recording_id)
    assert original is not None
    assert service.can_undo(recording_id) is False
    trimmed = service.trim(recording_id, 0.5, 2.0)
    assert trimmed.duration == pytest.approx(1.5, abs=0.08)
    assert trimmed.file_path == original.file_path
    assert Path(trimmed.file_path).stat().st_size == trimmed.file_size
    assert trimmed.transcript is None
    assert trimmed.transcript_status == TranscriptStatus.NONE
    markers = database.list_markers(recording_id)
    assert [marker.note for marker in markers] == ["前", "中"]
    assert markers[0].time_offset == pytest.approx(0.0, abs=0.02)
    assert markers[1].time_offset == pytest.approx(0.5, abs=0.02)
    waveform = database.get_waveform(recording_id)
    assert waveform is not None
    assert waveform.peaks.size >= 140
    assert service.can_undo(recording_id) is True
    backups = list((tmp_path / "Backups" / recording_id).glob("*.json"))
    assert len(backups) == 1 and '"status": "applied"' in backups[0].read_text(encoding="utf-8")


def test_undo_restores_audio_metadata_markers_waveform_and_transcript(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    service, database, recording_id = setup_clip(tmp_path, ffmpeg)
    original = database.get_recording(recording_id)
    assert original is not None
    original_markers = database.list_markers(recording_id)
    original_waveform = database.get_waveform(recording_id)
    assert original_waveform is not None
    original_bytes = Path(original.file_path).read_bytes()
    service.trim(recording_id, 0.5, 2.0)
    restored = service.undo(recording_id)
    assert restored.duration == pytest.approx(original.duration, abs=0.03)
    assert restored.transcript == original.transcript
    assert restored.transcript_status == original.transcript_status
    assert database.get_recording(recording_id) == restored
    assert Path(restored.file_path).read_bytes() == original_bytes
    assert database.list_markers(recording_id) == original_markers
    restored_waveform = database.get_waveform(recording_id)
    assert restored_waveform is not None
    np.testing.assert_allclose(restored_waveform.peaks, original_waveform.peaks)
    assert service.can_undo(recording_id) is False
    with pytest.raises(RecorderError) as caught:
        service.undo(recording_id)
    assert caught.value.code == "nothing_to_undo"


def test_invalid_trim_leaves_file_database_and_backups_unchanged(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    service, database, recording_id = setup_clip(tmp_path, ffmpeg)
    original = database.get_recording(recording_id)
    assert original is not None
    original_bytes = Path(original.file_path).read_bytes()
    with pytest.raises(RecorderError) as caught:
        service.trim(recording_id, 2.5, 1.0)
    assert caught.value.code == "invalid_trim"
    assert database.get_recording(recording_id) == original
    assert Path(original.file_path).read_bytes() == original_bytes
    assert service.can_undo(recording_id) is False
    backup_dir = tmp_path / "Backups" / recording_id
    assert not list(backup_dir.glob("*")) if backup_dir.exists() else True


def test_multiple_trims_create_stack_and_undo_restores_in_reverse(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    service, database, recording_id = setup_clip(tmp_path, ffmpeg)
    first = service.trim(recording_id, 0.0, 2.5)
    second = service.trim(recording_id, 0.25, 1.75)
    assert second.duration == pytest.approx(1.5, abs=0.08)
    restored_once = service.undo(recording_id)
    assert restored_once.duration == pytest.approx(first.duration, abs=0.05)
    assert service.can_undo(recording_id) is True
    restored_twice = service.undo(recording_id)
    assert restored_twice.duration == pytest.approx(3.0, abs=0.08)
    assert service.can_undo(recording_id) is False
    assert len(database.list_markers(recording_id)) == 3
