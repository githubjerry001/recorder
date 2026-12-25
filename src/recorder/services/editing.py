"""FFmpeg-backed trim and undo with audio, waveform, markers and transcript backups."""

from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from recorder.audio.ffmpeg import FFmpeg
from recorder.audio.waveform import compute_waveform
from recorder.data.database import Database
from recorder.errors import RecorderError, RecordingNotFoundError
from recorder.models import Marker, Recording, TranscriptStatus, WaveformData

LOGGER = logging.getLogger(__name__)
MAX_UNDO_LEVELS = 5


class ClipService:
    """Apply destructive trims only after a backup exists, with limited undo support."""

    def __init__(self, database: Database, ffmpeg: FFmpeg, backups_dir: str | Path) -> None:
        self.database = database
        self.ffmpeg = ffmpeg
        self.backups_dir = Path(backups_dir)
        self.backups_dir.mkdir(parents=True, exist_ok=True)

    def _backup_dir(self, recording_id: str) -> Path:
        return self.backups_dir / recording_id

    def can_undo(self, recording_id: str) -> bool:
        """Return whether an applied trim backup exists for this recording."""

        directory = self._backup_dir(recording_id)
        return any(
            path.name.endswith(".json") and self._manifest_status(path) == "applied"
            for path in directory.glob("*.json")
        )

    @staticmethod
    def _manifest_status(path: Path) -> str | None:
        try:
            payload: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return str(payload.get("status")) if isinstance(payload, dict) else None

    def _applied_manifests(self, recording_id: str) -> list[Path]:
        directory = self._backup_dir(recording_id)
        if not directory.is_dir():
            return []
        paths = [
            path
            for path in directory.glob("*.json")
            if self._manifest_status(path) == "applied"
        ]
        return sorted(paths, key=lambda item: item.name)

    def trim(self, recording_id: str, start_seconds: float, end_seconds: float) -> Recording:
        """Keep the requested interval, update metadata atomically and retain an undo backup."""

        recording = self.database.get_recording(recording_id)
        if recording is None:
            raise RecordingNotFoundError(recording_id)
        source = Path(recording.file_path)
        if not source.is_file():
            raise RecorderError("录音文件不存在，无法剪辑。", code="file_missing")
        info = self.ffmpeg.probe(source)
        end_seconds = min(end_seconds, info.duration)
        if start_seconds < 0 or end_seconds - start_seconds < 0.05 or end_seconds > info.duration + 0.06:
            raise RecorderError("剪辑区间无效，请选择有效的开始和结束时间。", code="invalid_trim")
        directory = self._backup_dir(recording_id)
        directory.mkdir(parents=True, exist_ok=True)
        backup_id = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f") + "-" + uuid.uuid4().hex[:6]
        backup_audio = directory / f"{backup_id}{source.suffix.lower()}"
        backup_peaks = directory / f"{backup_id}.wave.npy"
        manifest_path = directory / f"{backup_id}.json"
        old_waveform = self.database.get_waveform(recording_id)
        old_markers = self.database.list_markers(recording_id)
        temporary = source.with_name(f".{source.stem}.trim-{uuid.uuid4().hex[:8]}.tmp{source.suffix}")
        replaced = False
        shutil.copy2(source, backup_audio)
        if old_waveform is not None:
            np.save(backup_peaks, np.asarray(old_waveform.peaks, dtype=np.float32))
        manifest: dict[str, Any] = {
            "version": 1,
            "backup_id": backup_id,
            "recording_id": recording_id,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "status": "pending",
            "recording": asdict(recording),
            "markers": [asdict(marker) for marker in old_markers],
            "waveform": None
            if old_waveform is None
            else {
                "peaks_per_second": old_waveform.peaks_per_second,
                "file": backup_peaks.name,
                "count": int(old_waveform.peaks.size),
            },
            "audio_file": backup_audio.name,
        }
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            trimmed_info = self.ffmpeg.trim(source, temporary, start_seconds, end_seconds)
            new_waveform = compute_waveform(temporary, self.ffmpeg.executable)
            new_markers: list[Marker] = []
            for marker in old_markers:
                if start_seconds - 0.001 <= marker.time_offset <= end_seconds + 0.001:
                    new_markers.append(
                        Marker(
                            id=marker.id,
                            recording_id=marker.recording_id,
                            time_offset=max(0.0, min(trimmed_info.duration, marker.time_offset - start_seconds)),
                            note=marker.note,
                        )
                    )
            new_recording = replace(
                recording,
                duration=trimmed_info.duration,
                file_size=temporary.stat().st_size,
                transcript=None,
                transcript_status=int(TranscriptStatus.NONE),
            )
            os.replace(temporary, source)
            replaced = True
            self.database.apply_audio_edit(new_recording, new_waveform, new_markers)
        except Exception:
            temporary.unlink(missing_ok=True)
            if replaced:
                try:
                    restore_temp = source.with_name(f".{source.stem}.rollback-{uuid.uuid4().hex[:8]}.tmp{source.suffix}")
                    shutil.copy2(backup_audio, restore_temp)
                    os.replace(restore_temp, source)
                except OSError:
                    LOGGER.exception("trim_rollback_failed recording_id=%s", recording_id)
            for path in (manifest_path, backup_audio, backup_peaks):
                path.unlink(missing_ok=True)
            raise
        manifest["status"] = "applied"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self._prune(recording_id)
        LOGGER.info(
            "recording_trimmed recording_id=%s start=%.3f end=%.3f backup_id=%s",
            recording_id,
            start_seconds,
            end_seconds,
            backup_id,
        )
        return new_recording

    def undo(self, recording_id: str) -> Recording:
        """Restore the most recent trim backup, including markers, waveform and transcript cache."""

        recording = self.database.get_recording(recording_id)
        if recording is None:
            raise RecordingNotFoundError(recording_id)
        manifests = self._applied_manifests(recording_id)
        if not manifests:
            raise RecorderError("没有可撤销的剪辑。", code="nothing_to_undo")
        manifest_path = manifests[-1]
        payload: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
        directory = manifest_path.parent
        backup_audio = directory / str(payload["audio_file"])
        if not backup_audio.is_file():
            raise RecorderError("剪辑备份文件缺失，无法撤销。", code="backup_missing")
        source = Path(recording.file_path)
        backup_payload = payload["recording"]
        restored_recording = Recording(**backup_payload)
        restored_markers = [Marker(**item) for item in payload.get("markers", [])]
        waveform_payload = payload.get("waveform")
        waveform: WaveformData | None = None
        if isinstance(waveform_payload, dict):
            peaks_path = directory / str(waveform_payload["file"])
            peaks = np.load(peaks_path)
            waveform = WaveformData(peaks_per_second=int(waveform_payload["peaks_per_second"]), peaks=peaks)
        temporary = source.with_name(f".{source.stem}.undo-{uuid.uuid4().hex[:8]}.tmp{source.suffix}")
        shutil.copy2(backup_audio, temporary)
        os.replace(temporary, source)
        try:
            self.database.apply_audio_edit(restored_recording, waveform, restored_markers)
        except Exception:
            LOGGER.exception("undo_metadata_restore_failed recording_id=%s", recording_id)
            raise
        manifest_path.unlink(missing_ok=True)
        backup_audio.unlink(missing_ok=True)
        if isinstance(waveform_payload, dict):
            (directory / str(waveform_payload["file"])).unlink(missing_ok=True)
        LOGGER.info("recording_trim_undone recording_id=%s", recording_id)
        return restored_recording

    def _prune(self, recording_id: str) -> None:
        manifests = self._applied_manifests(recording_id)
        for old_manifest in manifests[:-MAX_UNDO_LEVELS]:
            try:
                payload: Any = json.loads(old_manifest.read_text(encoding="utf-8"))
                directory = old_manifest.parent
                audio = directory / str(payload.get("audio_file", ""))
                old_manifest.unlink(missing_ok=True)
                if audio.name:
                    audio.unlink(missing_ok=True)
                waveform_payload = payload.get("waveform")
                if isinstance(waveform_payload, dict):
                    (directory / str(waveform_payload.get("file", ""))).unlink(missing_ok=True)
            except (OSError, json.JSONDecodeError, TypeError):
                LOGGER.warning("backup_prune_failed manifest=%s", old_manifest)
