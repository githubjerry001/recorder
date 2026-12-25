"""Pytest fixtures shared by unit and integration tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from recorder.audio.ffmpeg import FFmpeg

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture(scope="session")
def ffmpeg() -> FFmpeg:
    """Use the same resolved bundled FFmpeg binary as the application."""

    return FFmpeg()
