"""Modal text entry, trim selection, confirmation and error dialogs."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from recorder.errors import RecorderError
from recorder.models import WaveformData
from recorder.ui.theme import ThemeManager
from recorder.ui.widgets import WaveformWidget, make_divider, make_label


def describe_error(error: Exception) -> str:
    """Turn typed or unexpected exceptions into concise, non-technical text."""

    if isinstance(error, RecorderError):
        return error.user_message
    message = str(error).strip()
    return message if message else f"发生未预期错误（{type(error).__name__}）。"


def show_error(parent: QWidget | None, title: str, error: Exception | str) -> None:
    """Display an error message with a readable explanation."""

    text = error if isinstance(error, str) else describe_error(error)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Critical)
    box.setWindowTitle("Recorder")
    box.setText(title)
    box.setInformativeText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    ok_button = box.button(QMessageBox.StandardButton.Ok)
    if ok_button is not None:
        ok_button.setText("确定")
    box.exec()


def show_info(parent: QWidget | None, title: str, text: str) -> None:
    """Display a neutral information message."""

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle("Recorder")
    box.setText(title)
    box.setInformativeText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    ok_button = box.button(QMessageBox.StandardButton.Ok)
    if ok_button is not None:
        ok_button.setText("确定")
    box.exec()


def confirm(
    parent: QWidget | None,
    title: str,
    text: str,
    *,
    confirm_text: str = "确定",
    cancel_text: str = "取消",
    destructive: bool = False,
) -> bool:
    """Ask the user to confirm an action and return whether the confirm button was clicked."""

    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if destructive else QMessageBox.Icon.Question)
    box.setWindowTitle("Recorder")
    box.setText(title)
    box.setInformativeText(text)
    cancel_button = box.addButton(cancel_text, QMessageBox.ButtonRole.RejectRole)
    role = QMessageBox.ButtonRole.DestructiveRole if destructive else QMessageBox.ButtonRole.AcceptRole
    confirm_button = box.addButton(confirm_text, role)
    box.setDefaultButton(cancel_button if destructive else confirm_button)
    box.setEscapeButton(cancel_button)
    box.exec()
    return box.clickedButton() is confirm_button


class TextEntryDialog(QDialog):
    """One-field dialog with live validation, used for rename, markers and other text values."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        title: str,
        label: str,
        initial: str = "",
        placeholder: str = "",
        validator: Callable[[str], str | None] | None = None,
        helper: str = "",
        select_all: bool = False,
    ) -> None:
        super().__init__(parent)
        self._validator = validator
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(430)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)
        heading = make_label(label, "subsectionTitle")
        layout.addWidget(heading)
        if helper:
            helper_label = make_label(helper, "secondaryText", wrap=True)
            layout.addWidget(helper_label)
        self.input = QLineEdit(initial)
        self.input.setPlaceholderText(placeholder)
        self.input.setClearButtonEnabled(True)
        self.input.setAccessibleName(label)
        layout.addWidget(self.input)
        self.error_label = make_label("", "errorLabel", wrap=True)
        self.error_label.setMinimumHeight(18)
        layout.addWidget(self.error_label)
        layout.addSpacing(4)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        self.cancel_button = QPushButton("取消")
        self.ok_button = QPushButton("确定")
        self.ok_button.setObjectName("primaryButton")
        self.ok_button.setDefault(True)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)
        self.cancel_button.clicked.connect(self.reject)
        self.ok_button.clicked.connect(self.accept)
        self.input.textChanged.connect(self._validate)
        self._validate(initial)
        self.input.selectAll() if select_all else self.input.setCursorPosition(len(initial))
        self.input.setFocus()

    def _validate(self, text: str) -> None:
        message = self._validator(text) if self._validator is not None else None
        self.error_label.setText(message or "")
        self.ok_button.setEnabled(message is None)
        self.input.setProperty("invalid", "true" if message else "false")
        self.input.style().unpolish(self.input)
        self.input.style().polish(self.input)

    def value(self) -> str:
        """Return the trimmed text value entered by the user."""

        return self.input.text().strip()

    def accept(self) -> None:
        if self.ok_button.isEnabled():
            super().accept()


class TrimDialog(QDialog):
    """Choose the interval to keep using precise spin boxes and synchronized sliders."""

    def __init__(
        self,
        parent: QWidget | None,
        *,
        duration: float,
        waveform: WaveformData | None,
        theme: ThemeManager,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("剪辑录音")
        self.setModal(True)
        self.setMinimumWidth(640)
        self._duration = max(0.05, float(duration))
        self._syncing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(12)
        layout.addWidget(make_label("选择要保留的区间", "subsectionTitle"))
        layout.addWidget(
            make_label(
                "剪辑会保留高亮选区并删除其余部分。转录结果会被清除，区间外的标记会被移除；完成后可在录音项右键菜单中撤销剪辑。",
                "secondaryText",
                wrap=True,
            )
        )
        preview = QFrame()
        preview.setObjectName("card")
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(12, 8, 12, 8)
        self.waveform = WaveformWidget(theme, preview, interactive=False)
        self.waveform.setMinimumHeight(170)
        preview_layout.addWidget(self.waveform)
        layout.addWidget(preview)
        if waveform is not None:
            self.waveform.set_data(waveform.peaks, self._duration, waveform.peaks_per_second)
        else:
            self.waveform.set_data([], self._duration)
        self.start_spin = self._make_spin(self._duration)
        self.end_spin = self._make_spin(self._duration)
        self.end_spin.setValue(self._duration)
        self.start_slider = QSlider(Qt.Orientation.Horizontal)
        self.end_slider = QSlider(Qt.Orientation.Horizontal)
        for slider in (self.start_slider, self.end_slider):
            slider.setRange(0, 1000)
            slider.setSingleStep(1)
            slider.setPageStep(50)
        self.end_slider.setValue(1000)
        layout.addLayout(self._time_row("开始", self.start_spin, self.start_slider))
        layout.addLayout(self._time_row("结束", self.end_spin, self.end_slider))
        self.error_label = make_label("", "errorLabel", wrap=True)
        layout.addWidget(self.error_label)
        layout.addWidget(make_divider())
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel_button = QPushButton("取消")
        self.ok_button = QPushButton("保留此区间")
        self.ok_button.setObjectName("primaryButton")
        buttons.addWidget(cancel_button)
        buttons.addWidget(self.ok_button)
        layout.addLayout(buttons)
        cancel_button.clicked.connect(self.reject)
        self.ok_button.clicked.connect(self.accept)
        self.start_spin.valueChanged.connect(self._spin_changed)
        self.end_spin.valueChanged.connect(self._spin_changed)
        self.start_slider.valueChanged.connect(self._slider_changed)
        self.end_slider.valueChanged.connect(self._slider_changed)
        self._update_preview()

    def _make_spin(self, maximum: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setDecimals(2)
        spin.setRange(0.0, maximum)
        spin.setSingleStep(0.1)
        spin.setSuffix(" 秒")
        spin.setMinimumWidth(150)
        spin.setKeyboardTracking(False)
        return spin

    def _time_row(self, label: str, spin: QDoubleSpinBox, slider: QSlider) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        caption = make_label(label, "secondaryText")
        caption.setFixedWidth(42)
        row.addWidget(caption)
        row.addWidget(spin)
        row.addWidget(slider, 1)
        return row

    def _spin_changed(self, _value: float) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            start = self.start_spin.value()
            end = self.end_spin.value()
            if start > end - 0.05:
                sender = self.sender()
                if sender is self.start_spin:
                    start = max(0.0, end - 0.05)
                    self.start_spin.setValue(start)
                else:
                    end = min(self._duration, start + 0.05)
                    self.end_spin.setValue(end)
            self.start_slider.setValue(int(round(start / self._duration * 1000)))
            self.end_slider.setValue(int(round(end / self._duration * 1000)))
        finally:
            self._syncing = False
        self._update_preview()

    def _slider_changed(self, _value: int) -> None:
        if self._syncing:
            return
        self._syncing = True
        try:
            start = self.start_slider.value() / 1000.0 * self._duration
            end = self.end_slider.value() / 1000.0 * self._duration
            if start > end - 0.05:
                if self.sender() is self.start_slider:
                    start = max(0.0, end - 0.05)
                else:
                    end = min(self._duration, start + 0.05)
            self.start_spin.setValue(round(start, 2))
            self.end_spin.setValue(round(end, 2))
        finally:
            self._syncing = False
        self._update_preview()

    def _update_preview(self) -> None:
        start, end = self.values()
        self.waveform.set_selection(start, end)
        if end - start < 0.05:
            self.error_label.setText("保留区间至少需要 0.05 秒。")
            self.ok_button.setEnabled(False)
        else:
            minutes, seconds = divmod(end - start, 60)
            self.error_label.setText("")
            self.ok_button.setEnabled(True)
            self.ok_button.setText(f"保留 {int(minutes):02d}:{seconds:05.2f}")

    def values(self) -> tuple[float, float]:
        """Return the selected kept interval ``(start_seconds, end_seconds)``."""

        return (self.start_spin.value(), min(self._duration, self.end_spin.value()))
