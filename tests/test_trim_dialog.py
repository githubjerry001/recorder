import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from recorder.ui.dialogs import TrimDialog
from recorder.ui.theme import ThemeManager


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def test_trim_start_time_can_move_and_keeps_start_before_end(qt_app) -> None:
    theme = ThemeManager(qt_app)
    theme.apply_mode("light", force=True)
    dialog = TrimDialog(None, duration=10.0, waveform=None, theme=theme)
    try:
        assert dialog.start_spin.maximum() == pytest.approx(10.0)
        dialog.start_spin.setValue(2.0)
        assert dialog.values() == pytest.approx((2.0, 10.0))
        assert dialog.start_slider.value() == pytest.approx(200, abs=2)

        dialog.end_spin.setValue(6.0)
        assert dialog.values() == pytest.approx((2.0, 6.0))

        # Moving start past end-0.05 pulls it back instead of silently resetting it.
        dialog.start_spin.setValue(8.0)
        assert dialog.values()[0] == pytest.approx(5.95)

        # Moving end before start+0.05 clamps the end to the start.
        dialog.end_spin.setValue(1.0)
        assert dialog.values()[1] == pytest.approx(6.0)
    finally:
        dialog.close()
        dialog.deleteLater()
