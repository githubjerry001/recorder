"""Startup recovery for interrupted recording sessions and cached WAV headers."""

from __future__ import annotations

import json
import logging
import os
import struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.models import Recording
from recorder.services.files import finalize_recording, remove_capture_cache

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class OrphanSession:
    """Validated manifest of a recording session that did not complete normally."""

    manifest_path: Path
    wav_path: Path
    session_id: str
    created_at_local: datetime
    noise_reduction: bool
    duration_hint: float


def _parse_local_datetime(raw: str) -> datetime | None:
    try:
        value = datetime.fromisoformat(raw)
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo is not None else value.astimezone()


def find_orphan_sessions(cache_dir: str | Path) -> list[OrphanSession]:
    """Return sessions with manifests whose recording never completed, newest first."""

    directory = Path(cache_dir)
    if not directory.is_dir():
        return []
    orphans: list[OrphanSession] = []
    for manifest_path in directory.glob("*.session.json"):
        try:
            payload: Any = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                continue
            if payload.get("status") == "completed":
                continue
            session_id = str(payload["session_id"])
            wav_name = str(payload["wav_file"])
            wav_path = directory / Path(wav_name).name
            if not wav_path.is_file() or not session_id:
                continue
            created = _parse_local_datetime(str(payload.get("created_at_local", "")))
            if created is None:
                created = datetime.fromtimestamp(wav_path.stat().st_mtime).astimezone()
            orphans.append(
                OrphanSession(
                    manifest_path=manifest_path,
                    wav_path=wav_path,
                    session_id=session_id,
                    created_at_local=created,
                    noise_reduction=bool(payload.get("noise_reduction", False)),
                    duration_hint=float(payload.get("duration", 0.0) or 0.0),
                )
            )
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            LOGGER.warning("recovery_manifest_skipped path=%s error=%s", manifest_path, type(error).__name__)
    orphans.sort(key=lambda item: item.created_at_local, reverse=True)
    return orphans


def repair_wav_header(wav_path: str | Path) -> int:
    """Repair RIFF/data sizes after a crash and return the recovered frame count."""

    path = Path(wav_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    with open(path, "r+b") as handle:
        header = handle.read(12)
        if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
            raise ValueError("Not a RIFF/WAVE file")
        block_align = 0
        data_size_offset: int | None = None
        data_start: int | None = None
        while True:
            chunk_header = handle.read(8)
            if len(chunk_header) < 8:
                break
            chunk_id, chunk_size = struct.unpack("<4sI", chunk_header)
            if chunk_id == b"fmt ":
                fmt = handle.read(min(chunk_size, 16))
                if len(fmt) >= 16:
                    _, channels, sample_rate, _, block_align, bits = struct.unpack("<HHIIHH", fmt[:16])
                    _ = (channels, sample_rate, bits)
                handle.seek(chunk_size - len(fmt), os.SEEK_CUR)
            elif chunk_id == b"data":
                data_size_offset = handle.tell() - 4
                data_start = handle.tell()
                break
            else:
                handle.seek(chunk_size + (chunk_size & 1), os.SEEK_CUR)
        if data_size_offset is None or data_start is None or block_align <= 0:
            raise ValueError("WAV file has no usable fmt or data chunk")
        actual_bytes = max(0, path.stat().st_size - data_start)
        actual_bytes -= actual_bytes % block_align
        handle.seek(data_size_offset)
        handle.write(struct.pack("<I", actual_bytes))
        handle.seek(4)
        handle.write(struct.pack("<I", min(0xFFFFFFFF, path.stat().st_size - 8)))
        handle.flush()
        os.fsync(handle.fileno())
        return actual_bytes // block_align


def recover_session(
    session: OrphanSession,
    *,
    database: Database,
    ffmpeg: FFmpeg,
    save_directory: Path,
) -> Recording:
    """Repair and finalize an interrupted WAV cache session into a normal library recording."""

    frames = repair_wav_header(session.wav_path)
    if frames <= 0:
        raise ValueError("Cached WAV contains no audio frames")
    recording = finalize_recording(
        database=database,
        ffmpeg=ffmpeg,
        wav_path=session.wav_path,
        save_directory=save_directory,
        created_at_local=session.created_at_local,
        markers=[],
        noise_reduction=session.noise_reduction,
        recording_id=session.session_id,
    )
    session.manifest_path.unlink(missing_ok=True)
    session.wav_path.unlink(missing_ok=True)
    LOGGER.info("recovery_completed session_id=%s recording_id=%s", session.session_id, recording.id)
    return recording


def discard_session(session: OrphanSession) -> None:
    """Delete an orphan session after the user explicitly declines recovery."""

    remove_capture_cache(session.wav_path, session.manifest_path)
