"""Custom-painted widgets that reproduce the Windows 11 Recorder layout and controls."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from recorder.audio.waveform import aggregate_time_range
from recorder.models import Marker, Recording
from recorder.ui.theme import ThemeManager

RECORD_RED = "#C43E3E"


def css_color(value: str) -> QColor:
    """Parse palette hex and ``rgba(r, g, b, a)`` strings into QColor for custom painting."""

    text = value.strip()
    if text.startswith("rgba(") and text.endswith(")"):
        parts = [part.strip() for part in text[5:-1].split(",")]
        if len(parts) == 4:
            try:
                return QColor(int(float(parts[0])), int(float(parts[1])), int(float(parts[2])), int(float(parts[3])))
            except ValueError:
                return QColor(0, 0, 0)
    color = QColor(text)
    if not color.isValid():
        # Convert CSS rgb() as well, although the app palette mostly uses rgba().
        if text.startswith("rgb(") and text.endswith(")"):
            parts = [part.strip() for part in text[4:-1].split(",")]
            try:
                return QColor(*(int(float(part)) for part in parts[:3]), 255)
            except ValueError:
                pass
        return QColor("#000000")
    return color


def format_list_timestamp(created_at: str) -> str:
    """Format a stored UTC timestamp as the localized short date shown in the Recorder list."""

    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return created_at
    if parsed.tzinfo is None:
        return parsed.strftime("%Y/%m/%d %H:%M")
    local = parsed.astimezone()
    return f"{local.year}/{local.month}/{local.day} {local.hour}:{local.minute:02d}"


def format_list_duration(seconds: float) -> str:
    """Format ``M:SS`` or ``H:MM:SS`` using the compact style in the side list."""

    total = max(0, int(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_clock_centis(seconds: float) -> str:
    """Format the large transport timer as ``HH:MM:SS.cc`` (hundredths)."""

    total = max(0, int(float(seconds) * 100))
    centis = total % 100
    whole = total // 100
    hours, remainder = divmod(whole, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{centis:02d}"


def format_ruler_time(seconds: float) -> str:
    """Format a ruler tick as ``MM:SS:CC`` exactly as the Windows Recorder timeline does."""

    total = max(0, int(round(float(seconds) * 100.0 - 1e-7)))
    minutes, remainder = divmod(total, 6000)
    whole_seconds, centis = divmod(remainder, 100)
    return f"{minutes:02d}:{whole_seconds:02d}:{centis:02d}"


class ElidedLabel(QLabel):
    """A label that elides its full text to the available width and exposes the full tooltip."""

    def __init__(self, text: str = "", parent: QWidget | None = None, mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight) -> None:
        super().__init__(parent)
        self._full_text = ""
        self._mode = mode
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.setFullText(text)

    def setFullText(self, text: str) -> None:  # noqa: N802 - mirrors QLabel API
        """Store complete text and display its elided form for the current width."""

        self._full_text = text
        self.setToolTip(text)
        self.setAccessibleName(text)
        self._sync()

    def fullText(self) -> str:  # noqa: N802
        """Return the unelided text."""

        return self._full_text

    def _sync(self) -> None:
        metrics = QFontMetrics(self.font())
        width = max(0, self.width())
        display = metrics.elidedText(self._full_text, self._mode, width) if width > 0 else ""
        super().setText(display)

    def resizeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in {QEvent.Type.FontChange, QEvent.Type.StyleChange}:
            self._sync()


class ReferenceWaveform(QWidget):
    """Large Recorder timeline: ruler labels, bracket, waveform, red knob and playback head."""

    seekRequested = Signal(float)

    RULER_TICKS = 8

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._driving_dark = theme.dark
        self._mode = "empty"  # empty, loaded, recording
        self._peaks = np.empty(0, dtype=np.float32)
        self._pps = 100
        self._duration = 0.0
        self._position = 0.0
        self._markers: list[tuple[float, str]] = []
        self._dragging = False
        self.setMinimumHeight(260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(False)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        theme.changed.connect(self._on_theme_changed)

    # -- state -----------------------------------------------------------------

    def clear_for_empty(self) -> None:
        """Show the empty canvas with zeroed ruler and start playhead."""

        self._mode = "empty"
        self._peaks = np.empty(0, dtype=np.float32)
        self._pps = 100
        self._duration = 0.0
        self._position = 0.0
        self._markers = []
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_loaded(self, peaks: Sequence[float] | np.ndarray, duration: float, pps: int = 100) -> None:
        """Show a recording's waveform and enable seeking."""

        self._mode = "loaded"
        self._peaks = np.asarray(peaks, dtype=np.float32).reshape(-1)
        self._pps = max(1, int(pps))
        self._duration = max(0.0, float(duration))
        self._position = 0.0
        self._markers = []
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._duration > 0 else Qt.CursorShape.ArrowCursor)
        self.update()

    def set_recording(self) -> None:
        """Switch to the full-width red live recording canvas."""

        self._mode = "recording"
        self._peaks = np.empty(0, dtype=np.float32)
        self._pps = 100
        self._duration = 0.0
        self._position = 0.0
        self._markers = []
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def set_recording_peaks(self, peaks: Sequence[float] | np.ndarray, duration: float, pps: int = 10) -> None:
        """Update live recording bars while keeping the center record line."""

        self._peaks = np.asarray(peaks, dtype=np.float32).reshape(-1)
        self._pps = max(1, int(pps))
        self._duration = max(0.0, float(duration))
        self.update()

    def set_position(self, seconds: float) -> None:
        """Move the playback head, clamped to the loaded recording."""

        target = max(0.0, min(self._duration if self._mode == "loaded" else 0.0, float(seconds)))
        if abs(target - self._position) > 0.0005:
            self._position = target
            self.update()

    def position(self) -> float:
        """Return the current head position in seconds."""

        return self._position

    def set_markers(self, markers: Sequence[Marker | float | tuple[float, str]]) -> None:
        """Store timeline markers for red circular pins."""

        values: list[tuple[float, str]] = []
        for marker in markers:
            if isinstance(marker, Marker):
                values.append((marker.time_offset, marker.note))
            elif isinstance(marker, (tuple, list)):
                values.append((float(marker[0]), str(marker[1])))
            else:
                values.append((float(marker), ""))
        self._markers = values
        self.update()

    def _on_theme_changed(self, dark: bool) -> None:
        self._driving_dark = dark
        self.update()

    # -- painting --------------------------------------------------------------

    @property
    def _c(self) -> dict[str, str]:
        return self._theme.colors()

    def _paint_recording(self, painter: QPainter) -> None:
        w, h = float(self.width()), float(self.height())
        red = QColor(self._c["ref_record"])
        center_x = w / 2.0
        # A lone red line at the center is the untouched recording state in Windows Recorder.
        if self._peaks.size == 0 or self._duration <= 0.0:
            pen = QPen(red, 2.4)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.drawLine(QPointF(center_x, 18.0), QPointF(center_x, h - 18.0))
            return
        center_y = h / 2.0
        margin = 0.0
        usable = max(1.0, w - margin * 2.0)
        columns = max(1, int(usable // 3.0))
        span = max(self._duration, self._peaks.size / self._pps)
        count = int(self._peaks.size)
        if count >= columns:
            values = aggregate_time_range(self._peaks, self._pps, 0.0, span, columns)
        else:
            values = np.interp(
                np.linspace(0.0, count - 1, columns), np.arange(count), self._peaks
            ).astype(np.float32)
        maximum = float(values.max()) if values.size else 0.0
        if maximum > 0.0001:
            values = np.clip(values / maximum, 0.0, 1.0)
        max_half = h * 0.34
        step = usable / columns
        pen = QPen(red, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        for column in range(columns):
            amplitude = float(values[column])
            if amplitude <= 0.0005:
                continue
            half = max(1.2, amplitude * max_half)
            x = margin + (column + 0.5) * step
            painter.drawLine(QPointF(x, center_y - half), QPointF(x, center_y + half))
        # The red center record line stays visible over the live waveform.
        line_pen = QPen(red, 2.0)
        painter.setPen(line_pen)
        painter.drawLine(QPointF(center_x, 18.0), QPointF(center_x, h - 18.0))

    def _paint_normal(self, painter: QPainter) -> None:
        c = self._c
        w, h = float(self.width()), float(self.height())
        left = 30.0
        right = 28.0
        plot_w = max(1.0, w - left - right)
        text_color = css_color(c["text"])
        secondary = css_color(c["text_secondary"])
        divider = css_color(c["subtle_border"])
        record = QColor(c["ref_record"])
        pps = self._pps
        duration = self._duration if self._mode == "loaded" else 0.0

        # Ruler labels: eight evenly spaced ticks; leading/trailing labels are clamped inside.
        ruler_font = QFont(self.font())
        ruler_font.setPixelSize(12)
        painter.setFont(ruler_font)
        painter.setPen(QPen(secondary))
        metrics = QFontMetrics(ruler_font)
        label_width = metrics.horizontalAdvance("00:00:00") + 8
        for index in range(self.RULER_TICKS):
            ratio = index / (self.RULER_TICKS - 1)
            x = left + ratio * plot_w
            label = format_ruler_time(duration * ratio) if duration > 0 else "00:00:00"
            rect = QRectF(x - label_width / 2.0, 2.0, label_width, 24.0)
            if index == 0:
                rect.moveLeft(left - 1.0)
            elif index == self.RULER_TICKS - 1:
                rect.moveRight(left + plot_w + 1.0)
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter), label)
            if 0 < index < self.RULER_TICKS - 1:
                tick_top = 31.0
                painter.setPen(QPen(secondary, 1.3))
                painter.drawLine(QPointF(x, tick_top), QPointF(x, tick_top + 11.0))
        # Corner brackets (top-left and top-right).
        bracket_pen = QPen(text_color, 1.5)
        painter.setPen(bracket_pen)
        bracket_top = 30.0
        arm = 10.0
        bracket_left = left - 2.0
        bracket_right = left + plot_w + 2.0
        painter.drawLine(QPointF(bracket_left, bracket_top), QPointF(bracket_left + arm, bracket_top))
        painter.drawLine(QPointF(bracket_left, bracket_top), QPointF(bracket_left, bracket_top + 10.0))
        painter.drawLine(QPointF(bracket_right - arm, bracket_top), QPointF(bracket_right, bracket_top))
        painter.drawLine(QPointF(bracket_right, bracket_top), QPointF(bracket_right, bracket_top + 10.0))

        wave_top = 88.0
        wave_bottom = max(wave_top + 20.0, h - 10.0)
        line_bottom = max(wave_top + 20.0, h - 58.0)
        center_y = (wave_top + wave_bottom) / 2.0
        half_height = (wave_bottom - wave_top) / 2.0

        # Center divider line behind the recording.
        line = QColor(divider)
        if line.alpha() == 255:
            line.setAlpha(34 if self._driving_dark else 10)
        painter.setPen(QPen(line, 1.0))
        painter.drawLine(QPointF(left, center_y), QPointF(left + plot_w, center_y))

        has_peaks = self._mode == "loaded" and self._peaks.size > 0 and duration > 0
        if has_peaks:
            columns = max(1, int(plot_w // 2.0))
            values = aggregate_time_range(self._peaks, pps, 0.0, duration, columns)
            maximum = float(values.max()) if values.size else 0.0
            if maximum > 0.001:
                values = np.clip(values / maximum, 0.0, 1.0)
            step = plot_w / columns
            wave_color = css_color(c["ref_wave"])
            wave_pen = QPen(wave_color, 1.0)
            wave_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            painter.setPen(wave_pen)
            max_half = half_height * 0.78
            for column in range(columns):
                amplitude = float(values[column])
                half = max(1.0, amplitude * max_half)
                x = left + (column + 0.5) * step
                painter.drawLine(QPointF(x, center_y - half), QPointF(x, center_y + half))

        # Marker pins (red circle with a subtle stem) drawn above the waveform body.
        if duration > 0:
            for offset, _note in self._markers:
                if offset < 0.0 or offset > duration:
                    continue
                mx = left + (offset / duration) * plot_w
                my = wave_top + 12.0
                painter.setPen(QPen(record, 1.6))
                painter.drawLine(QPointF(mx, my + 5.0), QPointF(mx, my + 14.0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(record)
                painter.drawEllipse(QPointF(mx, my), 4.2, 4.2)

        # Playback knob and head: at the far left when empty.
        ratio = 0.0 if self._mode != "loaded" or duration <= 0 else max(0.0, min(1.0, self._position / duration))
        head_x = left + ratio * plot_w
        knob_top = 33.0
        knob_w = 22.0
        knob_h = 22.0
        path = QPainterPath()
        path.addRoundedRect(QRectF(head_x - knob_w / 2.0, knob_top, knob_w, knob_h), 3.6, 3.6)
        path.moveTo(head_x - 7.0, knob_top + knob_h - 1.0)
        path.lineTo(head_x + 7.0, knob_top + knob_h - 1.0)
        path.lineTo(head_x, knob_top + knob_h + 8.0)
        path.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(text_color)
        painter.drawPath(path)
        head_pen = QPen(text_color, 2.8)
        head_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(head_pen)
        painter.drawLine(QPointF(head_x, knob_top + knob_h + 14.0), QPointF(head_x, line_bottom))

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._mode == "recording":
            self._paint_recording(painter)
        else:
            self._paint_normal(painter)

    # -- mouse seeking ---------------------------------------------------------

    def _seek_from_x(self, x: float) -> None:
        if self._mode != "loaded" or self._duration <= 0.0:
            return
        left = 30.0
        right = 28.0
        width = max(1.0, float(self.width()) - left - right)
        ratio = max(0.0, min(1.0, (float(x) - left) / width))
        target = ratio * self._duration
        self._position = target
        self.update()
        self.seekRequested.emit(target)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._mode != "loaded" or self._duration <= 0.0:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._seek_from_x(event.position().x())
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._seek_from_x(event.position().x())
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            event.accept()


class RecordCircleButton(QAbstractButton):
    """Large red record button that turns into a white stop button while recording."""

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._mode = "record"
        self.setFixedSize(73, 73)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("开始录制")
        self.setToolTip("开始录制")
        theme.changed.connect(lambda _dark: self.update())

    def set_mode(self, mode: str) -> None:
        """Switch between the red record disc and the white stop disc."""

        self._mode = "stop" if mode == "stop" else "record"
        self.setAccessibleName("停止录制" if self._mode == "stop" else "开始录制")
        self.setToolTip("停止录制" if self._mode == "stop" else "开始录制")
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2.0, 2.0, -2.0, -2.0)
        center = rect.center()
        if self._mode == "record":
            color = QColor(self._theme.colors()["ref_record"])
            if self.underMouse() and self.isEnabled():
                color = color.lighter(111)
            if not self.isEnabled():
                color.setAlpha(100)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            painter.drawEllipse(rect)
            ring_color = QColor("#FFFFFF")
            if not self.isEnabled():
                ring_color.setAlpha(170)
            painter.setPen(QPen(ring_color, 3.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 13.0, 13.0)
        else:
            fill = QColor("#FFFFFF")
            if not self.isEnabled():
                fill = QColor(self._theme.colors()["surface_disabled"])
                if fill.alpha() == 0:
                    fill.setAlpha(60)
            elif self.underMouse():
                fill = QColor("#F3F3F3")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawEllipse(rect)
            icon_color = QColor(self._theme.colors()["text"])
            if not self.isEnabled():
                icon_color = QColor(self._theme.colors()["text_disabled"])
            painter.setBrush(icon_color)
            square = QRectF(center.x() - 10.5, center.y() - 10.5, 21.0, 21.0)
            painter.drawRoundedRect(square, 2.6, 2.6)



class PlayCircleButton(QAbstractButton):
    """Circular play/pause button used by both playback and the recording pause toggle."""

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._mode = "play"
        self._outlined = False
        self.setFixedSize(70, 70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        theme.changed.connect(lambda _dark: self.update())

    def set_mode(self, mode: str, *, outlined: bool | None = None) -> None:
        """Set ``play`` or ``pause`` and optionally use the outlined playing circle."""

        self._mode = "pause" if mode == "pause" else "play"
        if outlined is not None:
            self._outlined = outlined
        label = "暂停" if self._mode == "pause" else "播放"
        self.setAccessibleName(label)
        self.setToolTip(label)
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
        center = rect.center()
        fill = QColor(c["card_strong"])
        if self.isEnabled():
            fill = QColor("#FFFFFF") if not self._theme.dark else QColor("#383838")
            if self.underMouse():
                fill = QColor("#F7F7F7") if not self._theme.dark else QColor("#424242")
        else:
            fill = QColor("#FFFFFF") if not self._theme.dark else QColor("#303030")
            fill.setAlpha(110 if not self._theme.dark else 120)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawEllipse(rect)
        if self._mode == "pause" and self._outlined:
            pen = QPen(QColor(c["text"]) if self.isEnabled() else QColor(c["text_disabled"]), 1.9)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect)
        else:
            painter.setPen(QPen(css_color(c["subtle_border"]), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect)
        icon_color = QColor(c["text"]) if self.isEnabled() else QColor(c["text_disabled"])
        if not self.isEnabled() and not self._theme.dark:
            icon_color = QColor("#7F7F7F")
        if not self.isEnabled() and self._theme.dark:
            icon_color = QColor("#8A8A8A")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(icon_color)
        if self._mode == "play":
            triangle = QPolygonF(
                [
                    QPointF(center.x() - 6.5, center.y() - 12.0),
                    QPointF(center.x() + 12.0, center.y()),
                    QPointF(center.x() - 6.5, center.y() + 12.0),
                ]
            )
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.drawPolygon(triangle)
        else:
            painter.drawRoundedRect(QRectF(center.x() - 9.0, center.y() - 10.0, 6.0, 20.0), 1.6, 1.6)
            painter.drawRoundedRect(QRectF(center.x() + 3.0, center.y() - 10.0, 6.0, 20.0), 1.6, 1.6)


class ArcSpinner(QWidget):
    """Tiny red partial circle beside ``播放就绪...`` / ``正在加载预览...``."""

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._angle = 0
        self._loading = False
        self._timer = QTimer(self)
        self._timer.setInterval(55)
        self._timer.timeout.connect(self._tick)
        self.setFixedSize(20, 20)
        theme.changed.connect(lambda _dark: self.update())

    def set_loading(self, loading: bool) -> None:
        """Animate the arc while the waveform is loading."""

        self._loading = loading
        if loading:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._angle = 315
        self.update()

    def _tick(self) -> None:
        self._angle = (self._angle + 24) % 360
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(self._theme.colors()["ref_record"]), 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        rect = QRectF(self.rect()).adjusted(3.0, 3.0, -3.0, -3.0)
        painter.drawArc(rect, (self._angle + 30) * 16, 245 * 16)


class DeviceButton(QWidget):
    """Bottom-left microphone selector: mic icon, elided device name and chevron."""

    clicked = Signal()

    def __init__(self, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._text = ""
        self._hover = False
        self._enabled = True
        self.setFixedHeight(40)
        self.setFixedWidth(232)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        theme.changed.connect(lambda _dark: self.update())

    def set_text(self, text: str) -> None:
        """Set the full selected microphone name; it is elided at paint time."""

        self._text = text
        self.setToolTip(text)
        self.setAccessibleName(f"选择录制设备。所选设备为: {text}")
        self.update()

    def set_enabled(self, enabled: bool) -> None:
        """Disable changing the endpoint while recording."""

        self._enabled = bool(enabled)
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)
        self.update()

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if (
            self._enabled
            and event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if self._enabled and event.key() in {Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect()).adjusted(0.5, 1.0, -0.5, -1.0)
        if self._hover and self._enabled:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(css_color(c["surface_hover"]))
            painter.drawRoundedRect(rect, 5.0, 5.0)
        color = css_color(c["text"] if self._enabled else c["text_disabled"])
        from recorder.ui.icons import icon

        icon("mic", c["text"] if self._enabled else c["text_disabled"], 19).paint(
            painter, QRectF(4.0, (rect.height() - 19.0) / 2.0, 19.0, 19.0).toRect()
        )
        font = QFont(self.font())
        font.setPixelSize(16)
        painter.setFont(font)
        painter.setPen(QPen(color))
        metrics = QFontMetrics(font)
        available = max(0.0, rect.width() - 28.0 - 24.0)
        text = metrics.elidedText(self._text, Qt.TextElideMode.ElideRight, int(available))
        painter.drawText(
            QRectF(29.0, 0.0, available, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            text,
        )
        icon("chevron_down", c["text_secondary"] if self._enabled else c["text_disabled"], 14).paint(
            painter, QRectF(rect.width() - 20.0, (rect.height() - 14.0) / 2.0, 14.0, 14.0).toRect()
        )


class TextChevronButton(QAbstractButton):
    """Flat text button with a trailing down chevron, used for the playback speed."""

    def __init__(self, theme: ThemeManager, text: str = "1 ×", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._text = text
        self._hover = False
        self.setFixedHeight(38)
        self.setFixedWidth(63)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("更改播放速度")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        theme.changed.connect(lambda _dark: self.update())

    def set_text(self, text: str) -> None:
        """Update the visible speed label."""

        self._text = text
        self.setAccessibleName(f"更改播放速度，已选择播放速度 {text}")
        self.update()

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._hover and self.isEnabled():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(css_color(c["surface_hover"]))
            painter.drawRoundedRect(rect, 5.0, 5.0)
        color = css_color(c["text"] if self.isEnabled() else c["text_disabled"])
        font = QFont(self.font())
        font.setPixelSize(17)
        painter.setFont(font)
        painter.setPen(QPen(color))
        painter.drawText(
            QRectF(8.0, 0.0, rect.width() - 28.0, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self._text,
        )
        from recorder.ui.icons import icon

        chevron_color = c["text_secondary"] if self.isEnabled() else c["text_disabled"]
        icon("chevron_down", chevron_color, 18).paint(
            painter, QRectF(rect.width() - 20.0, (rect.height() - 18.0) / 2.0, 18.0, 18.0).toRect()
        )


class ChoiceGroup:
    """Exclusive group for custom-painted WinUI-style radio rows."""

    def __init__(self) -> None:
        self.rows: list[RadioRow] = []
        self.current: RadioRow | None = None

    def add(self, row: RadioRow) -> RadioRow:
        self.rows.append(row)
        row._group = self
        row._last = not self.rows or row is self.rows[-1]
        for index, item in enumerate(self.rows):
            item._last = index == len(self.rows) - 1
            item.update()
        return row

    def set_current(self, row: RadioRow) -> bool:
        """Select one row without emitting; return whether the current choice changed."""

        if self.current is row:
            return False
        self.current = row
        for item in self.rows:
            item.set_selected(item is row)
        return True

    def select_value(self, value: str) -> bool:
        """Select the row with a given persisted value without emitting a click."""

        target = next((row for row in self.rows if row.value == value), None)
        return self.set_current(target) if target is not None else False


class RadioRow(QWidget):
    """One right-aligned radio indicator row matching Recorder's expansion list."""

    clicked = Signal(object)

    def __init__(
        self,
        label: str,
        value: str,
        theme: ThemeManager,
        *,
        height: int = 52,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.label = label
        self.value = value
        self._theme = theme
        self._group: ChoiceGroup | None = None
        self._selected = False
        self._last = False
        self._hover = False
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(label)
        self.setToolTip(label)
        theme.changed.connect(lambda _dark: self.update())

    def set_selected(self, selected: bool) -> None:
        """Update radio visual state."""

        if self._selected != selected:
            self._selected = selected
            self.update()

    def is_selected(self) -> bool:
        """Return whether this row is the current choice."""

        return self._selected

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._activate()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in {Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            self._activate()
            event.accept()
            return
        super().keyPressEvent(event)

    def _activate(self) -> None:
        if self._group is not None:
            if self._group.set_current(self):
                self.clicked.emit(self.value)
        else:
            self.clicked.emit(self.value)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect())
        if self._hover:
            painter.fillRect(rect, css_color(c["surface_hover"]))
        if not self._last:
            sep = css_color(c["subtle_border"])
            if sep.alpha() == 255:
                sep.setAlpha(60 if self._theme.dark else 32)
            painter.setPen(QPen(sep, 1.0))
            painter.drawLine(QPointF(12.0, rect.bottom() - 0.5), QPointF(rect.right() - 12.0, rect.bottom() - 0.5))
        font = QFont(self.font())
        font.setPixelSize(16)
        painter.setFont(font)
        painter.setPen(QPen(css_color(c["text"])))
        painter.drawText(
            QRectF(24.0, 0.0, rect.width() - 86.0, rect.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.label,
        )
        center = QPointF(rect.right() - 40.0, rect.center().y())
        if self._selected:
            painter.setPen(QPen(css_color(c["ref_record"]), 4.6))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 8.2, 8.2)
        else:
            painter.setPen(QPen(css_color(c["text_tertiary"]), 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(center, 8.7, 8.7)


class ReferenceListItem(QFrame):
    """Sidebar recording entry: title, localized date, short duration and red selection bar."""

    clicked = Signal(object)
    contextRequested = Signal(object, QPoint)

    def __init__(self, recording: Recording, theme: ThemeManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.recording = recording
        self._theme = theme
        self.setObjectName("refListItem")
        self.setProperty("selected", False)
        self.setFixedHeight(89)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu_requested)
        self.setAccessibleName(
            f"{recording.display_name}，创建于 {format_list_timestamp(recording.created_at)}，"
            f"长度 {format_list_duration(recording.duration)}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 9, 20, 10)
        layout.setSpacing(13)
        self.accent = QFrame()
        self.accent.setObjectName("refAccentBar")
        self.accent.setFixedSize(4, 60)
        self.accent.setVisible(False)
        self.accent.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.accent.setStyleSheet(f"background-color: {theme.colors()['accent']}; border-radius: 2px;")
        theme.changed.connect(self._refresh_accent)
        layout.addWidget(self.accent, 0, Qt.AlignmentFlag.AlignVCenter)
        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(0)
        self.title_label = ElidedLabel(recording.display_name)
        self.title_label.setObjectName("refListTitle")
        self.title_label.setFixedHeight(20)
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text_column.addWidget(self.title_label)
        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(8)
        self.date_label = QLabel(format_list_timestamp(recording.created_at))
        self.date_label.setObjectName("refListMeta")
        self.date_label.setFixedHeight(24)
        self.date_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        meta_row.addWidget(self.date_label)
        meta_row.addStretch(1)
        self.duration_label = QLabel(format_list_duration(recording.duration))
        self.duration_label.setObjectName("refListMeta")
        self.duration_label.setFixedHeight(24)
        self.duration_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        meta_row.addWidget(self.duration_label)
        text_column.addLayout(meta_row)
        layout.addLayout(text_column, 1)

    def _refresh_accent(self, _dark: bool = False) -> None:
        self.accent.setStyleSheet(
            f"background-color: {self._theme.colors()['accent']}; border-radius: 2px;"
        )

    def set_selected(self, selected: bool) -> None:
        """Show or hide the red left bar and selected card style."""

        if self.property("selected") == selected:
            return
        self.setProperty("selected", bool(selected))
        self.accent.setVisible(bool(selected))
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _activate(self) -> None:
        self.clicked.emit(self.recording)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._activate()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in {Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            self._activate()
            event.accept()
            return
        super().keyPressEvent(event)

    def _context_menu_requested(self, local_pos: QPoint) -> None:
        self.contextRequested.emit(self.recording, self.mapToGlobal(local_pos))
