"""Validated, atomically persisted per-user settings."""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from recorder.paths import _is_writable_directory, default_recordings_dir

LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 1
THEMES = ("system", "light", "dark")
TRANSCRIPTION_LANGUAGE_OPTIONS = (
    ("auto", "自动检测"),
    ("zh", "简体中文"),
    ("yue", "粤语"),
    ("en", "English"),
)
TRANSCRIPTION_LANGUAGES = tuple(value for value, _label in TRANSCRIPTION_LANGUAGE_OPTIONS)
TRANSCRIPTION_MODELS = ("tiny", "base", "small")
RECORDING_FORMATS = ("aac", "mp3", "wma", "flac", "wav")
AUDIO_QUALITIES = ("auto", "best", "high", "medium")


@dataclass(slots=True)
class AppSettings:
    """User preferences with safe defaults for every field."""

    schema_version: int = SCHEMA_VERSION
    save_directory: str = field(default_factory=lambda: str(default_recordings_dir()))
    default_input_device: str | None = None
    noise_reduction: bool = False
    transcription_language: str = "auto"
    transcription_model: str = "small"
    recording_format: str = "aac"
    audio_quality: str = "auto"
    theme: str = "system"

    def normalized(self) -> AppSettings:
        """Return a copy with invalid persisted fields replaced by documented defaults."""

        default = AppSettings()
        save_dir = self.save_directory.strip() if isinstance(self.save_directory, str) else ""
        if not save_dir or not Path(save_dir).is_absolute():
            save_dir = default.save_directory
        device = self.default_input_device
        device = device.strip() if isinstance(device, str) and device.strip() else None
        language = self.transcription_language if self.transcription_language in TRANSCRIPTION_LANGUAGES else "auto"
        model = self.transcription_model if self.transcription_model in TRANSCRIPTION_MODELS else "small"
        recording_format = self.recording_format if self.recording_format in RECORDING_FORMATS else "aac"
        audio_quality = self.audio_quality if self.audio_quality in AUDIO_QUALITIES else "auto"
        theme = self.theme if self.theme in THEMES else "system"
        return AppSettings(
            schema_version=SCHEMA_VERSION,
            save_directory=save_dir,
            default_input_device=device,
            noise_reduction=self.noise_reduction if isinstance(self.noise_reduction, bool) else default.noise_reduction,
            transcription_language=language,
            transcription_model=model,
            recording_format=recording_format,
            audio_quality=audio_quality,
            theme=theme,
        )


class SettingsService:
    """Load, validate and atomically save settings under one JSON file."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).resolve()
        self._settings = self._load()

    @property
    def current(self) -> AppSettings:
        """Return the current immutable-by-convention settings snapshot."""

        return replace(self._settings)

    def _load(self) -> AppSettings:
        if not self.path.exists():
            return AppSettings().normalized()
        try:
            raw: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            LOGGER.warning("settings_load_failed path=%s error=%s", self.path, type(error).__name__)
            return AppSettings().normalized()
        if not isinstance(raw, dict):
            LOGGER.warning("settings_invalid_root path=%s", self.path)
            return AppSettings().normalized()
        known = {item.name for item in AppSettings.__dataclass_fields__.values()}
        values = {key: value for key, value in raw.items() if key in known}
        try:
            return AppSettings(**values).normalized()
        except (TypeError, ValueError):
            LOGGER.warning("settings_invalid_values path=%s", self.path)
            return AppSettings().normalized()

    def save(self, settings: AppSettings | None = None) -> AppSettings:
        """Atomically write settings and return the normalized saved snapshot."""

        candidate = (settings or self._settings).normalized()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.{uuid.uuid4().hex[:8]}.tmp")
        try:
            temporary.write_text(
                json.dumps(asdict(candidate), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)
        self._settings = candidate
        return self.current

    def update(self, **changes: Any) -> AppSettings:
        """Apply named preference changes, validate them together and persist atomically."""

        known = {item.name for item in AppSettings.__dataclass_fields__.values()}
        unknown = set(changes) - known
        if unknown:
            raise TypeError(f"Unknown settings: {', '.join(sorted(unknown))}")
        return self.save(replace(self._settings, **changes))

    def ensure_save_directory(self) -> Path:
        """Return a writable save directory, falling back below the app data root.

        The Windows Documents folder may be protected by OneDrive, Controlled Folder
        Access or restrictive inherited permissions. A recording must not be lost just
        because that location cannot be written, so use the application-owned
        ``Recordings`` directory when the configured path is not writeable.
        """

        directory = Path(self._settings.save_directory)
        problem: OSError | None = None
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            problem = error
        else:
            if _is_writable_directory(directory):
                return directory
            problem = PermissionError(f"Save directory is not writeable: {directory}")

        fallback = self.path.parent / "Recordings"
        if fallback != directory and _is_writable_directory(fallback):
            LOGGER.warning(
                "save_directory_fallback configured=%s fallback=%s error=%s",
                directory,
                fallback,
                type(problem).__name__,
            )
            self.update(save_directory=str(fallback))
            return fallback
        raise problem
