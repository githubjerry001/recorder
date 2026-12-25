"""Service container passed to UI pages."""

from __future__ import annotations

from dataclasses import dataclass

from recorder.audio.ffmpeg import FFmpeg
from recorder.data.database import Database
from recorder.paths import AppPaths
from recorder.services.editing import ClipService
from recorder.services.settings import SettingsService
from recorder.services.transcribe import TranscriptionService


@dataclass(slots=True)
class RecorderContext:
    """Process-wide services constructed once at application startup."""

    paths: AppPaths
    database: Database
    settings_service: SettingsService
    ffmpeg: FFmpeg
    transcription: TranscriptionService
    clip_service: ClipService
