"""Regression tests for keeping transcript text aligned with audio playback."""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, QPoint, Signal
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from pytestqt.qtbot import QtBot

from recorder.data.database import Database
from recorder.models import Recording, TranscriptSegment, TranscriptStatus, serialize_transcript
from recorder.ui.reference_extras import TranscriptDialog
from recorder.ui.theme import ThemeManager


class _PlaybackSignals(QObject):
    positionChanged = Signal(int)
    playbackStateChanged = Signal(object)

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._position_ms = 0

    def position_ms(self) -> int:
        return self._position_ms

    def emit_position(self, milliseconds: int) -> None:
        self._position_ms = milliseconds
        self.positionChanged.emit(milliseconds)


class _Host(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.playback = _PlaybackSignals(self)


@pytest.fixture()
def transcript_dialog(qapp: QApplication, qtbot: QtBot, tmp_path: Path):
    segments = [
        TranscriptSegment(
            start_time=float(index),
            end_time=float(index) + 0.8,
            text=f"这是第 {index + 1} 段用于验证语音、文本与滚动条同步的转录文字。",
        )
        for index in range(36)
    ]
    recording = Recording(
        id="transcript-sync",
        file_path=str(tmp_path / "recording.m4a"),
        display_name="转录滚动测试",
        created_at="2026-12-26T00:00:00Z",
        duration=40.0,
        file_size=1,
        transcript=serialize_transcript(segments),
        transcript_status=int(TranscriptStatus.SUCCESS),
    )
    database = Database(tmp_path / "recorder.db")
    database.add_recording(recording)
    saved = database.get_recording(recording.id)
    assert saved is not None
    host = _Host()
    qtbot.addWidget(host)
    theme = ThemeManager(qapp)
    theme.apply_mode("light", force=True)
    dialog = TranscriptDialog(SimpleNamespace(database=database), theme, saved, host)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    yield SimpleNamespace(dialog=dialog, playback=host.playback, recording=saved)
    dialog.close()
    dialog.deleteLater()


def _is_visible_in_scroll(dialog: TranscriptDialog, row: object) -> bool:
    top = row.mapTo(dialog.scroll.viewport(), QPoint(0, 0)).y()  # type: ignore[attr-defined]
    bottom = top + row.height()  # type: ignore[attr-defined]
    return top >= -1 and bottom <= dialog.scroll.viewport().height() + 1


def test_transcript_highlights_and_scrolls_with_playback(transcript_dialog: SimpleNamespace) -> None:
    dialog: TranscriptDialog = transcript_dialog.dialog
    playback: _PlaybackSignals = transcript_dialog.playback
    dialog.show()
    # Wait for the shown dialog to lay out its rows and expose a scroll range.
    QTest.qWait(80)
    bar = dialog.scroll.verticalScrollBar()
    assert bar.maximum() > 0
    rows = dialog._rows
    assert len(rows) == 36
    assert rows[0].property("transcriptActive") is True
    assert rows[1].property("transcriptActive") is False
    assert bar.value() == 0

    playback.emit_position(int(rows[24].segment.start_time * 1000) + 250)
    assert dialog._active_row is rows[24]
    assert rows[24].property("transcriptActive") is True
    assert rows[0].property("transcriptActive") is False
    QTest.qWait(320)
    forward_value = bar.value()
    assert forward_value > 0
    assert _is_visible_in_scroll(dialog, rows[24])

    # Seeking or rewinding moves both the highlight and the scrollbar backwards.
    playback.emit_position(int(rows[4].segment.start_time * 1000) + 250)
    assert dialog._active_row is rows[4]
    assert rows[4].property("transcriptActive") is True
    assert rows[24].property("transcriptActive") is False
    QTest.qWait(320)
    assert 0 <= bar.value() < forward_value
    assert _is_visible_in_scroll(dialog, rows[4])

    # Clicking a passage immediately makes it current and requests an audio seek.
    requested: list[float] = []
    dialog.seekRequested.connect(requested.append)
    rows[12].clicked.emit(rows[12].segment.start_time)
    assert requested == [pytest.approx(rows[12].segment.start_time)]
    assert dialog._active_row is rows[12]
    QTest.qWait(320)
    assert _is_visible_in_scroll(dialog, rows[12])

    # End-of-media/stop rewinds to the first passage and the top of the transcript.
    playback.playbackStateChanged.emit(QMediaPlayer.PlaybackState.StoppedState)
    assert dialog._active_row is rows[0]
    QTest.qWait(320)
    assert bar.value() == 0


def test_closing_transcript_detaches_playback_handlers(
    transcript_dialog: SimpleNamespace, qapp: QApplication
) -> None:
    dialog: TranscriptDialog = transcript_dialog.dialog
    playback: _PlaybackSignals = transcript_dialog.playback
    dialog.show()
    qapp.processEvents()
    playback.emit_position(int(dialog._rows[20].segment.start_time * 1000) + 100)
    assert dialog._active_row is dialog._rows[20]

    dialog.reject()
    qapp.processEvents()
    assert dialog._playback is None

    # Rejected dialogs remain parent-owned until deleted, so stale playback
    # signals must not touch their widgets after the window has been closed.
    playback.emit_position(int(dialog._rows[30].segment.start_time * 1000) + 100)
    assert dialog._active_row is dialog._rows[20]
