"""Recording names, file operations, import scans and recording finalization."""

from __future__ import annotations

import logging
import os
import re
import shutil
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from send2trash import send2trash

from recorder.audio.ffmpeg import FORMAT_EXTENSIONS, FFmpeg
from recorder.audio.waveform import compute_waveform
from recorder.data.database import Database
from recorder.errors import (
    DiskSpaceError,
    InvalidNameError,
    NameConflictError,
    RecorderError,
    RecordingNotFoundError,
)
from recorder.models import Recording, TranscriptStatus, WaveformData

LOGGER = logging.getLogger(__name__)

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
SUPPORTED_FORMATS = ("m4a", "wav", "mp3", "wma", "flac")
MIN_FREE_BYTES_TO_START = 200 * 1024 * 1024
MIN_FREE_BYTES_TO_SAVE = 32 * 1024 * 1024


def default_recording_name(created_local: datetime | None = None) -> str:
    """Return ``录音 yyyy-MM-dd HH:mm`` using local time."""

    moment = created_local or datetime.now().astimezone()
    return f"录音 {moment:%Y-%m-%d %H:%M}"


def make_safe_filename_stem(display_name: str) -> str:
    """Convert a display name into a Windows-safe filename without its extension."""

    cleaned = _INVALID_FILENAME_CHARS.sub(lambda match: "-" if match.group(0) == ":" else "_", display_name)
    cleaned = " ".join(cleaned.split()).strip(" .")
    if not cleaned:
        cleaned = "录音"
    if cleaned.upper() in _RESERVED_NAMES:
        cleaned = f"_{cleaned}"
    return cleaned[:120].rstrip(" .") or "录音"


def validate_display_name(display_name: str) -> str:
    """Validate and normalize a user-entered display name, or raise ``InvalidNameError``."""

    name = display_name.strip()
    if not name:
        raise InvalidNameError("录音名称不能为空。")
    if len(name) > 200:
        raise InvalidNameError("录音名称不能超过 200 个字符。")
    if any(ord(character) < 32 for character in name):
        raise InvalidNameError("录音名称不能包含控制字符。")
    if name in {".", ".."}:
        raise InvalidNameError("该名称不可用。")
    return name


def check_name_conflict(
    database: Database,
    display_name: str,
    *,
    exclude_id: str | None = None,
) -> None:
    """Raise ``NameConflictError`` when another recording already uses this name."""

    wanted = display_name.casefold()
    for existing in database.list_recordings():
        if existing.id != exclude_id and existing.display_name.casefold() == wanted:
            raise NameConflictError("已存在同名录音，请换一个名称。")


def unique_recording_name(
    database: Database,
    base_name: str,
    save_directory: Path,
    extension: str = "m4a",
    *,
    exclude_id: str | None = None,
    exclude_path: Path | None = None,
) -> str:
    """Find a display name whose sanitized destination filename also does not exist yet."""

    taken = {
        item.display_name.casefold()
        for item in database.list_recordings()
        if item.id != exclude_id
    }
    ignored_path = os.path.normcase(os.path.abspath(str(exclude_path))) if exclude_path is not None else None
    index = 1
    while True:
        candidate = base_name if index == 1 else f"{base_name} ({index})"
        destination = save_directory / f"{make_safe_filename_stem(candidate)}.{extension}"
        destination_taken = destination.exists() and (
            ignored_path is None
            or os.path.normcase(os.path.abspath(str(destination))) != ignored_path
        )
        if candidate.casefold() not in taken and not destination_taken:
            return candidate
        index += 1


def is_supported_audio(path: str | Path) -> bool:
    """Return whether a path uses an extension supported by the recorder."""

    return Path(path).suffix.lower().lstrip(".") in SUPPORTED_FORMATS


def find_recording_by_path(database: Database, path: str | Path) -> Recording | None:
    """Locate a recording by normalized absolute file path."""

    target = os.path.normcase(os.path.abspath(str(path)))
    for recording in database.list_recordings():
        if os.path.normcase(os.path.abspath(recording.file_path)) == target:
            return recording
    return None


def ensure_disk_space(directory: Path, required_bytes: int) -> None:
    """Raise ``DiskSpaceError`` when the directory's volume has less free space than required."""

    directory.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(directory).free
    if free < required_bytes:
        required_mb = required_bytes // (1024 * 1024)
        raise DiskSpaceError(f"可用磁盘空间不足，需要至少 {required_mb} MB 空间。")


def rename_recording(database: Database, recording_id: str, new_name: str) -> Recording:
    """Validate, rename the audio file on disk and update the database with rollback on failure."""

    recording = database.get_recording(recording_id)
    if recording is None:
        raise RecordingNotFoundError(recording_id)
    name = validate_display_name(new_name)
    check_name_conflict(database, name, exclude_id=recording_id)
    old_path = Path(recording.file_path)
    if not old_path.is_file():
        raise RecorderError("录音文件不存在，无法重命名。", code="file_missing")
    new_path = old_path.with_name(f"{make_safe_filename_stem(name)}{old_path.suffix.lower()}")
    rename_needed = os.path.normcase(str(old_path)) != os.path.normcase(str(new_path))
    if rename_needed and new_path.exists():
        raise NameConflictError("目标位置已存在同名文件，请换一个名称。")
    updated = replace(recording, display_name=name, file_path=str(new_path))
    renamed = False
    try:
        if rename_needed:
            old_path.rename(new_path)
            renamed = True
        database.update_recording(updated)
    except Exception:
        if renamed:
            try:
                new_path.rename(old_path)
            except OSError:
                LOGGER.exception("rename_rollback_failed recording_id=%s", recording_id)
        raise
    return updated


def trash_recording(database: Database, recording_id: str) -> None:
    """Move the audio file to the Windows Recycle Bin, then remove its metadata."""

    recording = database.get_recording(recording_id)
    if recording is None:
        raise RecordingNotFoundError(recording_id)
    path = Path(recording.file_path)
    if path.exists():
        try:
            send2trash(str(path))
        except OSError as error:
            raise RecorderError("无法将录音移入回收站，文件可能正被占用。", code="trash_failed") from error
    database.delete_recording(recording_id)


def import_recording_file(
    path: str | Path,
    database: Database,
    ffmpeg: FFmpeg,
) -> Recording:
    """Probe, compute waveform peaks and add an existing M4A/WAV file to the library."""

    audio_path = Path(path).resolve()
    if not is_supported_audio(audio_path):
        raise RecorderError("仅支持导入 M4A 或 WAV 录音。", code="unsupported_audio")
    if not audio_path.is_file():
        raise RecorderError("要导入的音频文件不存在。", code="file_missing")
    existing = find_recording_by_path(database, audio_path)
    if existing is not None:
        return existing
    info = ffmpeg.probe(audio_path)
    waveform = compute_waveform(audio_path, ffmpeg.executable)
    created = datetime.fromtimestamp(audio_path.stat().st_mtime, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    display_name = unique_recording_name(
        database,
        audio_path.stem,
        audio_path.parent,
        audio_path.suffix.lstrip("."),
        exclude_path=audio_path,
    )
    recording = Recording(
        id=str(uuid.uuid4()),
        file_path=str(audio_path),
        display_name=display_name,
        created_at=created,
        duration=info.duration,
        file_size=audio_path.stat().st_size,
        format=audio_path.suffix.lower().lstrip("."),
        transcript=None,
        transcript_status=int(TranscriptStatus.NONE),
    )
    return database.add_recording(recording, waveform=waveform)


def scan_directory(database: Database, directory: Path, ffmpeg: FFmpeg) -> list[Recording]:
    """Import supported unreferenced audio files already present in a recordings folder."""

    if not directory.is_dir():
        return []
    imported: list[Recording] = []
    for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if not path.is_file() or not is_supported_audio(path):
            continue
        if find_recording_by_path(database, path) is not None:
            continue
        try:
            imported.append(import_recording_file(path, database, ffmpeg))
        except Exception as error:
            LOGGER.warning("import_skipped path=%s error=%s", path, type(error).__name__)
    return imported


def finalize_recording(
    *,
    database: Database,
    ffmpeg: FFmpeg,
    wav_path: Path,
    save_directory: Path,
    created_at_local: datetime,
    markers: list[tuple[float, str]],
    noise_reduction: bool,
    recording_id: str | None = None,
    display_name_base: str | None = None,
    recording_format: str = "aac",
    audio_quality: str = "auto",
) -> Recording:
    """Encode a finished WAV capture in the chosen Recorder format, compute peaks and persist."""

    if not wav_path.is_file():
        raise RecorderError("未找到录音缓存，无法保存。", code="cache_missing")
    ensure_disk_space(save_directory, MIN_FREE_BYTES_TO_SAVE)
    format_key = recording_format.lower()
    if format_key not in FORMAT_EXTENSIONS:
        format_key = "aac"
    extension = FORMAT_EXTENSIONS[format_key]
    base_name = display_name_base or default_recording_name(created_at_local)
    display_name = unique_recording_name(database, base_name, save_directory, extension)
    destination = save_directory / f"{make_safe_filename_stem(display_name)}.{extension}"
    created_utc = created_at_local.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    temporary_output = destination.with_name(f".{destination.stem}.{uuid.uuid4().hex[:8]}.tmp.{extension}")
    try:
        info = ffmpeg.encode_recording(
            wav_path,
            temporary_output,
            recording_format=format_key,
            audio_quality=audio_quality,
            noise_reduction=noise_reduction,
        )
        waveform = compute_waveform(temporary_output, ffmpeg.executable)
        os.replace(temporary_output, destination)
        size = destination.stat().st_size
    finally:
        temporary_output.unlink(missing_ok=True)
    recording = Recording(
        id=recording_id or str(uuid.uuid4()),
        file_path=str(destination),
        display_name=display_name,
        created_at=created_utc,
        duration=info.duration,
        file_size=size,
        format=extension,
        transcript=None,
        transcript_status=int(TranscriptStatus.NONE),
    )
    try:
        return database.add_recording(recording, markers=markers, waveform=waveform)
    except Exception:
        # The finalized audio file is kept so the user does not lose the recording; retry can re-import it.
        LOGGER.exception("recording_metadata_insert_failed path=%s", destination)
        raise


def export_recording(recording: Recording, destination: str | Path, ffmpeg: FFmpeg) -> None:
    """Export an existing recording as M4A or WAV based on the destination extension."""

    source = Path(recording.file_path)
    if not source.is_file():
        raise RecorderError("录音文件不存在，无法导出。", code="file_missing")
    target = Path(destination)
    output_format = target.suffix.lower().lstrip(".")
    if output_format not in {"m4a", "wav"}:
        raise RecorderError("仅支持导出 M4A 或 WAV。", code="unsupported_audio")
    ffmpeg.export(source, target, output_format)


def remove_capture_cache(wav_path: Path, manifest_path: Path | None = None) -> None:
    """Delete a finalized session's WAV and manifest from the private cache."""

    wav_path.unlink(missing_ok=True)
    if manifest_path is not None:
        manifest_path.unlink(missing_ok=True)


def waveform_from_cache(wav_path: Path, ffmpeg: FFmpeg) -> WaveformData:
    """Compute playback peaks from the cached WAV before encoding completes."""

    return compute_waveform(wav_path, ffmpeg.executable)


def safe_path_exists(path: str | Path) -> bool:
    """Convenience wrapper used by UI status markers for possibly missing files."""

    return Path(path).is_file()


def human_datetime(created_at: str) -> str:
    """Format a stored UTC ISO timestamp in local time for list rows and information panels."""

    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return created_at
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone().strftime("%Y-%m-%d %H:%M")


def any_to_str(value: Any) -> str:
    """Convert optional metadata values to strings for display."""

    return "" if value is None else str(value)
