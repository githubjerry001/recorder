"""Naming, rename rollback, trash, finalize, export and import-scan tests."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.errors import InvalidNameError, NameConflictError, RecorderError
from recorder.services.files import (
    check_name_conflict,
    default_recording_name,
    export_recording,
    human_datetime,
    import_recording_file,
    make_safe_filename_stem,
    rename_recording,
    scan_directory,
    trash_recording,
    unique_recording_name,
    validate_display_name,
)
from tests.helpers import create_finalized_recording, write_test_wav


def test_safe_filename_stem_handles_windows_rules() -> None:
    assert make_safe_filename_stem("录音 2026-12-25 01:30") == "录音 2026-12-25 01-30"
    assert "/" not in make_safe_filename_stem("a/b:c*d?e")
    assert make_safe_filename_stem("CON").startswith("_")
    assert make_safe_filename_stem("   ...   ") == "录音"
    assert len(make_safe_filename_stem("x" * 300)) <= 120


def test_display_name_validation_and_default_name() -> None:
    assert validate_display_name("  我的录音  ") == "我的录音"
    for bad in ("", "   ", "a\x00b", ".", ".."):
        with pytest.raises(InvalidNameError):
            validate_display_name(bad)
    name = default_recording_name()
    assert name.startswith("录音 ") and len(name) == len("录音 2026-12-25 01:30")


def test_name_conflict_is_case_insensitive_and_excludes_self(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(tmp_path, database, ffmpeg, name="Meeting")
    with pytest.raises(NameConflictError):
        check_name_conflict(database, "meeting")
    check_name_conflict(database, "MEETING", exclude_id=recording.id)
    check_name_conflict(database, "Another")


def test_unique_recording_name_accounts_for_existing_files(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    directory = tmp_path / "Recordings"
    directory.mkdir()
    (directory / "会议.m4a").write_bytes(b"occupied")
    assert unique_recording_name(database, "会议", directory) == "会议 (2)"
    (directory / "会议 (2).m4a").write_bytes(b"occupied")
    assert unique_recording_name(database, "会议", directory) == "会议 (3)"


def test_finalize_recording_writes_file_metadata_waveform_and_markers(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(
        tmp_path,
        database,
        ffmpeg,
        seconds=2.0,
        markers=[(0.5, "重点"), (1.4, "结尾")],
        name="最终录音",
    )
    path = Path(recording.file_path)
    assert path.is_file() and path.suffix == ".m4a"
    assert recording.display_name == "最终录音"
    assert recording.format == "m4a"
    assert recording.duration == pytest.approx(2.0, abs=0.08)
    assert recording.file_size == path.stat().st_size
    assert recording.transcript_status == 0 and recording.transcript is None
    assert [marker.note for marker in database.list_markers(recording.id)] == ["重点", "结尾"]
    waveform = database.get_waveform(recording.id)
    assert waveform is not None
    assert waveform.peaks_per_second == 100
    assert waveform.peaks.size >= 190
    assert recording.id in {item.id for item in database.list_recordings()}


def test_rename_updates_database_and_file_and_rejects_conflicts(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    first = create_finalized_recording(tmp_path, database, ffmpeg, name="原名")
    second = create_finalized_recording(tmp_path, database, ffmpeg, name="另一个", seconds=1.0)
    old_path = Path(first.file_path)
    renamed = rename_recording(database, first.id, "新名字")
    assert renamed.display_name == "新名字"
    assert Path(renamed.file_path).name == "新名字.m4a"
    assert Path(renamed.file_path).is_file() and not old_path.exists()
    renamed_file_path = renamed.file_path
    with pytest.raises(NameConflictError):
        rename_recording(database, first.id, "另一个")
    current = database.get_recording(first.id)
    assert current is not None
    assert current.display_name == "新名字"
    assert current.file_path == renamed_file_path
    assert Path(current.file_path).is_file()
    assert database.get_recording(second.id).display_name == "另一个"


def test_rename_missing_file_does_not_change_metadata(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(tmp_path, database, ffmpeg, name="待改名")
    Path(recording.file_path).unlink()
    with pytest.raises(RecorderError) as caught:
        rename_recording(database, recording.id, "改了")
    assert caught.value.code == "file_missing"
    assert database.get_recording(recording.id) == recording


def test_trash_uses_recycle_bin_then_deletes_metadata(tmp_path: Path, ffmpeg: FFmpeg, monkeypatch: pytest.MonkeyPatch) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(tmp_path, database, ffmpeg, name="待删除")
    calls: list[str] = []

    def fake_send2trash(path: str) -> None:
        calls.append(path)
        Path(path).unlink()

    monkeypatch.setattr("recorder.services.files.send2trash", fake_send2trash)
    trash_recording(database, recording.id)
    assert calls == [recording.file_path]
    assert database.get_recording(recording.id) is None
    assert not Path(recording.file_path).exists()


def test_export_recording_creates_wav(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = create_finalized_recording(tmp_path, database, ffmpeg, name="导出", seconds=1.2)
    target = tmp_path / "out" / "exported.wav"
    export_recording(recording, target, ffmpeg)
    assert target.is_file()
    info = ffmpeg.probe(target)
    assert info.codec == "pcm_s16le"
    assert info.duration == pytest.approx(1.2, abs=0.06)


def test_import_existing_file_is_idempotent_and_scan_skips_duplicates(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    directory = tmp_path / "Existing"
    directory.mkdir()
    wav = write_test_wav(directory / "旧录音.wav", seconds=0.8)
    imported = import_recording_file(wav, database, ffmpeg)
    assert imported.display_name == "旧录音"
    assert imported.format == "wav"
    assert database.get_waveform(imported.id) is not None
    again = import_recording_file(wav, database, ffmpeg)
    assert again.id == imported.id
    copy = directory / "副本.wav"
    shutil.copy2(wav, copy)
    scanned = scan_directory(database, directory, ffmpeg)
    assert [item.display_name for item in scanned] == ["副本"]
    assert len(scan_directory(database, directory, ffmpeg)) == 0
    assert len(database.list_recordings()) == 2


def test_scan_ignores_unsupported_and_missing_directory(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    database = Database(tmp_path / "recorder.db")
    assert scan_directory(database, tmp_path / "missing", ffmpeg) == []
    directory = tmp_path / "Other"
    directory.mkdir()
    (directory / "notes.txt").write_text("ignore", encoding="utf-8")
    (directory / "broken.m4a").write_bytes(b"broken")
    assert scan_directory(database, directory, ffmpeg) == []
    assert database.list_recordings() == []


def test_human_datetime_formats_utc_iso_without_raising_on_bad_value() -> None:
    assert len(human_datetime("2026-12-25T01:30:00Z")) == 16
    assert human_datetime("not-a-date") == "not-a-date"
