"""Domain models shared by storage, audio services and the desktop UI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import IntEnum
from typing import Any

import numpy as np


class TranscriptStatus(IntEnum):
    """Persisted transcription states defined by the technical specification."""

    NONE = 0
    SUCCESS = 1
    FAILED = 2


def utc_now_iso() -> str:
    """Return the current UTC time in a stable, second-resolution ISO-8601 form."""

    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def format_duration(seconds: float) -> str:
    """Format a duration as ``HH:MM:SS`` for timers, lists and transcript labels."""

    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


def format_size(size: int) -> str:
    """Format a byte count with binary units for the recording information panel."""

    value = float(max(0, size))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{int(value)} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"


@dataclass(frozen=True, slots=True)
class TranscriptSegment:
    """One locally recognized text segment aligned to the recording timeline."""

    start_time: float
    end_time: float
    text: str

    def to_dict(self) -> dict[str, Any]:
        """Convert the segment to the JSON fields persisted in ``Recordings.Transcript``."""

        return {"startTime": self.start_time, "endTime": self.end_time, "text": self.text}

    @classmethod
    def from_dict(cls, raw: Any) -> TranscriptSegment | None:
        """Parse one stored segment, returning ``None`` for malformed entries."""

        if not isinstance(raw, dict):
            return None
        try:
            start = float(raw["startTime"])
            end = float(raw["endTime"])
            text = raw["text"]
        except (KeyError, TypeError, ValueError):
            return None
        if not isinstance(text, str) or end < start:
            return None
        return cls(start_time=start, end_time=end, text=text)


def serialize_transcript(segments: list[TranscriptSegment]) -> str:
    """Serialize segments to compact UTF-8 JSON suitable for substring search."""

    return json.dumps([segment.to_dict() for segment in segments], ensure_ascii=False, separators=(",", ":"))


def parse_transcript(raw: str | None) -> list[TranscriptSegment]:
    """Decode cached segments while ignoring invalid JSON or malformed entries."""

    if not raw:
        return []
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(payload, list):
        return []
    segments = [TranscriptSegment.from_dict(item) for item in payload]
    return sorted((item for item in segments if item is not None), key=lambda item: item.start_time)


@dataclass(slots=True)
class Recording:
    """One persisted recording and its cached transcription metadata."""

    id: str
    file_path: str
    display_name: str
    created_at: str
    duration: float
    file_size: int
    format: str = "m4a"
    transcript: str | None = None
    transcript_status: int = int(TranscriptStatus.NONE)

    @property
    def segments(self) -> list[TranscriptSegment]:
        """Return the parsed, time-sorted transcript segments."""

        return parse_transcript(self.transcript)

    @property
    def duration_ms(self) -> int:
        """Return the duration in milliseconds for playback controls."""

        return max(0, int(round(self.duration * 1000)))

    @property
    def transcript_state(self) -> TranscriptStatus:
        """Return the persisted status as the typed enum, defaulting to untranscribed."""

        try:
            return TranscriptStatus(self.transcript_status)
        except ValueError:
            return TranscriptStatus.NONE


@dataclass(frozen=True, slots=True)
class Marker:
    """A user-created point of interest on a recording's timeline."""

    id: str
    recording_id: str
    time_offset: float
    note: str = ""


@dataclass(frozen=True, slots=True)
class WaveformData:
    """Normalized peak buckets persisted for memory-bounded waveform drawing."""

    peaks_per_second: int
    peaks: np.ndarray

    def __post_init__(self) -> None:
        normalized = np.asarray(self.peaks, dtype=np.float32).reshape(-1)
        object.__setattr__(self, "peaks", np.clip(normalized, 0.0, 1.0))
