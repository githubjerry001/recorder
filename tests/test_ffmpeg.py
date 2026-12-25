"""Real FFmpeg encoding, probing, export and trimming integration tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from recorder.audio.ffmpeg import FFmpeg
from recorder.errors import AudioProcessingError
from tests.helpers import write_test_wav


def test_probe_reports_wav_properties(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=1.5)
    info = ffmpeg.probe(wav)
    assert info.duration == pytest.approx(1.5, abs=0.03)
    assert info.sample_rate == 44100
    assert info.channels == 1
    assert info.codec == "pcm_s16le"


def test_probe_rejects_missing_and_corrupt_files(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    with pytest.raises(AudioProcessingError):
        ffmpeg.probe(tmp_path / "missing.m4a")
    bad = tmp_path / "bad.m4a"
    bad.write_bytes(b"not an audio file")
    with pytest.raises(AudioProcessingError):
        ffmpeg.probe(bad)


def test_encode_m4a_normalizes_and_reduces_noise(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=2.0, sample_rate=48000)
    destination = tmp_path / "out" / "encoded.m4a"
    info = ffmpeg.encode_m4a(wav, destination, noise_reduction=True)
    assert destination.is_file() and destination.stat().st_size > 1000
    assert info.duration == pytest.approx(2.0, abs=0.08)
    assert info.sample_rate == 44100
    assert info.channels == 1
    assert info.codec == "aac"
    assert not list(destination.parent.glob("*.tmp*"))


def test_export_wav_and_m4a_copy(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=1.2)
    m4a = tmp_path / "sine.m4a"
    ffmpeg.encode_m4a(wav, m4a)
    wav_export = tmp_path / "exported.wav"
    info = ffmpeg.export(m4a, wav_export, "wav")
    assert info.codec == "pcm_s16le"
    assert info.duration == pytest.approx(1.2, abs=0.08)
    assert wav_export.stat().st_size > 50000
    copied = tmp_path / "copied.m4a"
    ffmpeg.export(m4a, copied, "m4a")
    assert copied.read_bytes() == m4a.read_bytes()
    with pytest.raises(AudioProcessingError):
        ffmpeg.export(m4a, tmp_path / "wrong.mp3", "mp3")


def test_trim_m4a_and_wav_bounds(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=3.0)
    m4a = tmp_path / "sine.m4a"
    ffmpeg.encode_m4a(wav, m4a)
    trimmed = tmp_path / "trimmed.m4a"
    info = ffmpeg.trim(m4a, trimmed, 0.5, 1.5)
    assert info.duration == pytest.approx(1.0, abs=0.08)
    assert trimmed.is_file()
    wav_out = tmp_path / "trimmed.wav"
    info_wav = ffmpeg.trim(wav, wav_out, 0.25, 1.75)
    assert info_wav.duration == pytest.approx(1.5, abs=0.04)
    assert info_wav.codec == "pcm_s16le"
    with pytest.raises(AudioProcessingError):
        ffmpeg.trim(wav, tmp_path / "invalid.m4a", 2.5, 1.0)
    with pytest.raises(AudioProcessingError):
        ffmpeg.trim(wav, tmp_path / "invalid2.m4a", 1.0, 99.0)


def test_decode_for_transcription_creates_16k_mono_wav(tmp_path: Path, ffmpeg: FFmpeg) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=0.6, sample_rate=44100)
    m4a = tmp_path / "sine.m4a"
    ffmpeg.encode_m4a(wav, m4a)
    target = tmp_path / "speech.wav"
    ffmpeg.decode_for_transcription(m4a, target)
    info = ffmpeg.probe(target)
    assert info.sample_rate == 16000
    assert info.channels == 1
    assert info.codec == "pcm_s16le"
    assert info.duration == pytest.approx(0.6, abs=0.05)


@pytest.mark.parametrize(
    ("recording_format", "extension", "codec_prefix"),
    [
        ("aac", "m4a", "aac"),
        ("mp3", "mp3", "mp3"),
        ("wma", "wma", "wmav2"),
        ("flac", "flac", "flac"),
        ("wav", "wav", "pcm_s16le"),
    ],
)
def test_encode_recording_supports_all_recorder_format_choices(
    tmp_path: Path,
    ffmpeg: FFmpeg,
    recording_format: str,
    extension: str,
    codec_prefix: str,
) -> None:
    wav = write_test_wav(tmp_path / "sine.wav", seconds=0.8)
    destination = tmp_path / f"out.{extension}"
    info = ffmpeg.encode_recording(
        wav,
        destination,
        recording_format=recording_format,
        audio_quality="high",
        noise_reduction=False,
    )
    assert destination.is_file() and destination.stat().st_size > 1000
    assert info.duration == pytest.approx(0.8, abs=0.1)
    assert info.sample_rate == 44100
    assert info.channels == 1
    assert info.codec.startswith(codec_prefix)
    assert not list(tmp_path.glob("*.tmp*"))
