"""SQLite schema, queries, markers, transcripts and transactional edit tests."""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import replace
from pathlib import Path

import numpy as np

from recorder.data.database import SCHEMA_VERSION, Database
from recorder.models import (
    Marker,
    Recording,
    TranscriptSegment,
    TranscriptStatus,
    WaveformData,
    parse_transcript,
    serialize_transcript,
)


def make_recording(name: str = "录音 A", *, duration: float = 12.0, status: int = 0, transcript: str | None = None) -> Recording:
    return Recording(
        id=str(uuid.uuid4()),
        file_path=f"C:/Recordings/{name}.m4a",
        display_name=name,
        created_at="2026-12-25T01:00:00Z",
        duration=duration,
        file_size=2048,
        format="m4a",
        transcript=transcript,
        transcript_status=status,
    )


def test_schema_initialization_sets_version_and_tables(tmp_path: Path) -> None:
    path = tmp_path / "recorder.db"
    Database(path)
    with sqlite3.connect(path) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert version == SCHEMA_VERSION
    assert {"Recordings", "Markers", "WaveformPeaks"} <= tables


def test_add_get_list_and_update_recording(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = make_recording("第一条")
    database.add_recording(recording)
    assert database.get_recording(recording.id) == recording
    updated = replace(recording, display_name="改名后", duration=20.5)
    database.update_recording(updated)
    assert database.get_recording(recording.id) == updated
    assert database.list_recordings()[0].display_name == "改名后"


def test_search_sort_and_status_filter(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    one = make_recording("alpha 会议", duration=5.0, status=1, transcript='[{"startTime":0,"endTime":1,"text":"预算讨论"}]')
    two = make_recording("beta 备忘", duration=15.0)
    three = make_recording("100% 完成", duration=8.0, status=2)
    for recording in (one, two, three):
        database.add_recording(recording)
    assert [item.id for item in database.list_recordings(search="预算")] == [one.id]
    assert [item.id for item in database.list_recordings(search="alpha")] == [one.id]
    assert [item.id for item in database.list_recordings(search="%")] == [three.id]
    assert [item.id for item in database.list_recordings(sort="duration_desc")] == [two.id, three.id, one.id]
    assert {item.id for item in database.list_recordings(sort="name_asc")} == {one.id, two.id, three.id}
    assert [item.id for item in database.list_recordings(transcript_status=1)] == [one.id]
    assert [item.id for item in database.list_recordings(transcript_status=2)] == [three.id]
    assert len(database.list_recordings(transcript_status=0)) == 1


def test_recordings_sort_is_stable_and_default_newest_first(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    older = make_recording("旧", duration=1.0)
    newer = make_recording("新", duration=2.0)
    newer.created_at = "2026-12-25T02:00:00Z"
    database.add_recording(older)
    database.add_recording(newer)
    assert [item.id for item in database.list_recordings()] == [newer.id, older.id]


def test_markers_crud_order_and_cascade(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = make_recording()
    database.add_recording(recording, markers=[(9.0, "后"), (1.5, "前")])
    markers = database.list_markers(recording.id)
    assert [marker.time_offset for marker in markers] == [1.5, 9.0]
    added = database.add_marker(recording.id, 5.0, "中间")
    assert added.note == "中间"
    database.update_marker(added.id, time_offset=2.0, note="改过")
    changed = next(marker for marker in database.list_markers(recording.id) if marker.id == added.id)
    assert changed.time_offset == 2.0 and changed.note == "改过"
    database.delete_marker(added.id)
    assert len(database.list_markers(recording.id)) == 2
    database.delete_recording(recording.id)
    assert database.list_markers(recording.id) == []


def test_waveform_roundtrip_and_cascade(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = make_recording()
    database.add_recording(recording)
    waveform = WaveformData(peaks_per_second=100, peaks=np.array([0.1, 0.5, 1.0, 2.0, -0.2], dtype=np.float32))
    database.set_waveform(recording.id, waveform)
    loaded = database.get_waveform(recording.id)
    assert loaded is not None
    assert loaded.peaks_per_second == 100
    np.testing.assert_allclose(loaded.peaks, [0.1, 0.5, 1.0, 1.0, 0.0], atol=1e-6)
    database.delete_recording(recording.id)
    assert database.get_waveform(recording.id) is None


def test_apply_audio_edit_replaces_waveform_and_markers_atomically(tmp_path: Path) -> None:
    database = Database(tmp_path / "recorder.db")
    recording = make_recording()
    database.add_recording(recording, markers=[(1.0, "旧标记")])
    edited = replace(recording, duration=4.0, transcript=None, transcript_status=0)
    marker = Marker(id=str(uuid.uuid4()), recording_id=recording.id, time_offset=0.25, note="新标记")
    waveform = WaveformData(peaks_per_second=100, peaks=np.array([0.2, 0.4], dtype=np.float32))
    database.apply_audio_edit(edited, waveform, [marker])
    assert database.get_recording(recording.id) == edited
    assert database.list_markers(recording.id) == [marker]
    loaded = database.get_waveform(recording.id)
    assert loaded is not None
    np.testing.assert_allclose(loaded.peaks, [0.2, 0.4])
    database.apply_audio_edit(edited, None, [])
    assert database.get_waveform(recording.id) is None
    assert database.list_markers(recording.id) == []


def test_transcript_serialization_roundtrip_and_malformed_input() -> None:
    segments = [
        TranscriptSegment(start_time=1.25, end_time=3.5, text="第二段"),
        TranscriptSegment(start_time=0.0, end_time=1.0, text="第一段"),
    ]
    raw = serialize_transcript(segments)
    parsed = parse_transcript(raw)
    assert [segment.text for segment in parsed] == ["第一段", "第二段"]
    assert parse_transcript(None) == []
    assert parse_transcript("not json") == []
    assert parse_transcript('{"bad": true}') == []
    assert parse_transcript('[{"startTime":"x","endTime":1,"text":"bad"}]') == []
    assert parse_transcript('[{"startTime":5,"endTime":1,"text":"reversed"}]') == []


def test_status_enum_fallback_for_unknown_value() -> None:
    recording = make_recording(status=99)
    assert recording.transcript_state == TranscriptStatus.NONE
