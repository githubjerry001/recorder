"""Interrupted WAV session discovery, header repair and recovery tests."""

from __future__ import annotations

import json
import wave
from datetime import datetime
from pathlib import Path

import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.services.recovery import (
    discard_session,
    find_orphan_sessions,
    recover_session,
    repair_wav_header,
)
from tests.helpers import write_test_wav


def make_orphan_cache(tmp_path: Path, status: str = "recording") -> Path:
    cache = tmp_path / "Cache"
    cache.mkdir(exist_ok=True)
    session_id = "orphan-session-1"
    write_test_wav(cache / f"{session_id}.wav", seconds=1.0)
    manifest = {
        "version": 1,
        "session_id": session_id,
        "status": status,
        "wav_file": f"{session_id}.wav",
        "created_at_local": datetime(2026, 12, 25, 9, 15, 0).astimezone().isoformat(),
        "duration": 1.0,
        "noise_reduction": False,
    }
    (cache / f"{session_id}.session.json").write_text(json.dumps(manifest), encoding="utf-8")
    return cache


def test_repair_wav_header_recovers_frames_and_riff_sizes(tmp_path: Path) -> None:
    wav = write_test_wav(tmp_path / "crashed.wav", seconds=1.25)
    original = bytearray(wav.read_bytes())
    assert original[:4] == b"RIFF" and original[8:12] == b"WAVE"
    original[4:8] = (0).to_bytes(4, "little")
    data_index = original.index(b"data")
    original[data_index + 4 : data_index + 8] = (0).to_bytes(4, "little")
    wav.write_bytes(original)
    frames = repair_wav_header(wav)
    assert frames == int(1.25 * 44100)
    with wave.open(str(wav), "rb") as handle:
        assert handle.getnframes() == frames
        assert handle.getframerate() == 44100
        assert handle.getnchannels() == 1
    assert int.from_bytes(wav.read_bytes()[4:8], "little") == wav.stat().st_size - 8


def test_repair_wav_header_rejects_non_wav(tmp_path: Path) -> None:
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not a wav")
    with pytest.raises(ValueError):
        repair_wav_header(bad)
    with pytest.raises(FileNotFoundError):
        repair_wav_header(tmp_path / "missing.wav")


def test_find_orphan_sessions_sorts_newest_and_ignores_completed_or_missing(tmp_path: Path) -> None:
    cache = make_orphan_cache(tmp_path)
    orphans = find_orphan_sessions(cache)
    assert len(orphans) == 1
    assert orphans[0].session_id == "orphan-session-1"
    manifest_path = cache / "orphan-session-1.session.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    payload["status"] = "completed"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    assert find_orphan_sessions(cache) == []
    payload["status"] = "paused"
    manifest_path.write_text(json.dumps(payload), encoding="utf-8")
    (cache / "orphan-session-1.wav").unlink()
    assert find_orphan_sessions(cache) == []
    assert find_orphan_sessions(tmp_path / "missing") == []


def test_recover_session_encodes_and_inserts_recording_then_removes_cache(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    cache = make_orphan_cache(tmp_path)
    session = find_orphan_sessions(cache)[0]
    database = Database(tmp_path / "recorder.db")
    recording = recover_session(
        session,
        database=database,
        ffmpeg=ffmpeg,
        save_directory=tmp_path / "Recordings",
    )
    assert recording.id == "orphan-session-1"
    assert Path(recording.file_path).is_file()
    assert recording.format == "m4a"
    assert recording.duration == pytest.approx(1.0, abs=0.08)
    assert database.get_recording(recording.id) is not None
    assert not session.wav_path.exists()
    assert not session.manifest_path.exists()


def test_discard_session_removes_cache(tmp_path: Path) -> None:
    cache = make_orphan_cache(tmp_path)
    session = find_orphan_sessions(cache)[0]
    discard_session(session)
    assert not session.wav_path.exists()
    assert not session.manifest_path.exists()
