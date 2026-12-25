"""Settings validation, atomic persistence and fallback behavior."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from recorder.paths import default_recordings_dir
from recorder.services.settings import TRANSCRIPTION_LANGUAGE_OPTIONS, AppSettings, SettingsService


def test_defaults_are_absolute_and_normalized(tmp_path: Path) -> None:
    settings = SettingsService(tmp_path / "settings.json").current
    assert Path(settings.save_directory).is_absolute()
    assert settings.save_directory == str(default_recordings_dir())
    assert settings.default_input_device is None
    assert settings.noise_reduction is False
    assert settings.transcription_language == "auto"
    assert settings.transcription_model == "small"
    assert settings.recording_format == "aac"
    assert settings.audio_quality == "auto"
    assert settings.theme == "system"


def test_update_persists_atomically_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    saved = service.update(noise_reduction=True, theme="dark", transcription_language="zh", transcription_model="base")
    assert saved.noise_reduction is True
    assert saved.theme == "dark"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["noise_reduction"] is True
    assert raw["transcription_language"] == "zh"
    reloaded = SettingsService(path).current
    assert reloaded == saved
    assert not list(tmp_path.glob("*.tmp"))


def test_invalid_fields_fall_back_without_losing_valid_fields(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(
        json.dumps(
            {
                "save_directory": "relative/path",
                "default_input_device": 42,
                "noise_reduction": "yes",
                "transcription_language": "fr",
                "transcription_model": "large",
                "theme": "purple",
                "unknown": "ignored",
            }
        ),
        encoding="utf-8",
    )
    settings = SettingsService(path).current
    defaults = AppSettings().normalized()
    assert settings.save_directory == defaults.save_directory
    assert settings.default_input_device is None
    assert settings.noise_reduction is False
    assert settings.transcription_language == "auto"
    assert settings.transcription_model == "small"
    assert settings.recording_format == "aac"
    assert settings.audio_quality == "auto"
    assert settings.theme == "system"


def test_recorder_format_and_quality_choices_persist(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    for fmt in ("aac", "mp3", "wma", "flac", "wav"):
        service.update(recording_format=fmt)
        assert SettingsService(path).current.recording_format == fmt
    for quality in ("auto", "best", "high", "medium"):
        service.update(audio_quality=quality)
        assert SettingsService(path).current.audio_quality == quality
    service.update(recording_format="ogg", audio_quality="ultra")
    assert service.current.recording_format == "aac"
    assert service.current.audio_quality == "auto"


def test_corrupt_json_falls_back_to_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    settings = SettingsService(path).current
    assert settings == AppSettings().normalized()


def test_cantonese_language_option_persists_and_reloads(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    saved = service.update(transcription_language="yue")
    assert saved.transcription_language == "yue"
    assert SettingsService(path).current.transcription_language == "yue"
    assert ("yue", "粤语") in TRANSCRIPTION_LANGUAGE_OPTIONS


def test_unknown_setting_is_rejected(tmp_path: Path) -> None:
    service = SettingsService(tmp_path / "settings.json")
    with pytest.raises(TypeError):
        service.update(made_up_option=True)


def test_update_keeps_previous_value_when_unknown_key_raises(tmp_path: Path) -> None:
    service = SettingsService(tmp_path / "settings.json")
    before = service.current
    with pytest.raises(TypeError):
        service.update(theme="dark", made_up=True)
    assert service.current == before


def test_ensure_save_directory_creates_directory(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "Recordings"
    service = SettingsService(tmp_path / "settings.json")
    service.update(save_directory=str(target))
    assert service.ensure_save_directory() == target
    assert target.is_dir()


def test_ensure_save_directory_falls_back_to_app_data_recordings(tmp_path: Path) -> None:
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    path = tmp_path / "settings.json"
    service = SettingsService(path)
    service.update(save_directory=str(blocked))

    fallback = tmp_path / "Recordings"
    assert service.ensure_save_directory() == fallback
    assert fallback.is_dir()
    assert service.current.save_directory == str(fallback)
    assert SettingsService(path).current.save_directory == str(fallback)
