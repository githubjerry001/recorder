"""Reusable themed widgets, including the QPainter waveform and icon buttons."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal, Slot
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QSizePolicy, QWidget

from recorder.audio.waveform import aggregate_time_range
from recorder.models import Marker
from recorder.ui.icons import icon
from recorder.ui.theme import ThemeManager


class WaveformWidget(QWidget):
    """Symmetric bar waveform for live capture, thumbnails, playback, trimming and markers."""

    seekRequested = Signal(float)

    def __init__(
        self,
        theme: ThemeManager,
        parent: QWidget | None = None,
        *,
        compact: bool = False,
        interactive: bool = True,
    ) -> None:
        super().__init__(parent)
        self._theme = theme
        self._dark = theme.dark
        self._compact = compact
        self._interactive = interactive and not compact
        self._peaks = np.empty(0, dtype=np.float32)
        self._peaks_per_second = 100
        self._duration = 0.0
        self._position = 0.0
        self._markers: list[tuple[float, str]] = []
        self._live = False
        self._selection: tuple[float, float] | None = None
        self._dragging = False
        if compact:
            self.setFixedHeight(46)
            self.setMinimumWidth(96)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        else:
            self.setMinimumHeight(140)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if self._interactive else Qt.CursorShape.ArrowCursor
            )
        theme.changed.connect(self.set_dark)

    def sizeHint(self) -> QSize:
        """Provide a layout hint suited to thumbnails or full playback tracks."""

        return QSize(260, 46) if self._compact else QSize(680, 190)

    def set_data(self, peaks: Sequence[float] | np.ndarray, duration: float, peaks_per_second: int = 100) -> None:
        """Replace waveform samples and timeline information."""

        self._peaks = np.asarray(peaks, dtype=np.float32).reshape(-1)
        self._duration = max(0.0, float(duration))
        self._peaks_per_second = max(1, int(peaks_per_second))
        self._position = min(self._position, self._duration)
        self.update()

    def set_duration(self, duration: float) -> None:
        """Update total timeline duration while keeping samples unchanged."""

        self._duration = max(0.0, float(duration))
        self.update()

    def set_position(self, seconds: float) -> None:
        """Move the playback head or highlight edge to a timeline position."""

        target = max(0.0, min(max(self._duration, 0.0), float(seconds)))
        if abs(target - self._position) > 0.0005:
            self._position = target
            self.update()

    def position(self) -> float:
        """Return the current playback head position in seconds."""

        return self._position

    def set_markers(self, markers: Sequence[Marker | float | tuple[float, str]]) -> None:
        """Draw small circular markers at the supplied timeline offsets."""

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

    def set_live(self, live: bool) -> None:
        """Switch between live accent-only drawing and played/unplayed playback colors."""

        self._live = live
        self.update()

    def set_selection(self, start: float | None, end: float | None) -> None:
        """Shade a kept interval for the trim preview, or clear the selection with ``None``."""

        if start is None or end is None:
            self._selection = None
        else:
            self._selection = (max(0.0, start), max(0.0, end))
        self.update()

    @Slot(bool)
    def set_dark(self, dark: bool) -> None:
        """Repaint with the palette selected by the theme manager."""

        self._dark = dark
        self.update()

    def _span_for_layout(self) -> float:
        duration = self._duration
        if self._live and self._peaks.size:
            duration = max(duration, self._peaks.size / self._peaks_per_second)
        return max(duration, 0.0)

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt naming convention
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colors = self._theme.colors()
        accent = QColor(colors["accent"])
        muted = QColor(colors["wave_muted"])
        rect = self.rect().adjusted(0, 1, 0, -1)
        width = rect.width()
        height = rect.height()
        if width <= 4 or height <= 4:
            return
        center_y = rect.center().y() + 0.5
        pitch = 3 if self._compact else 4
        bar_width = 1.8 if self._compact else 2.4
        columns = max(1, int(width // pitch))
        total_width = columns * pitch
        origin_x = rect.left() + (width - total_width) / 2.0
        span = self._span_for_layout()
        painter.setPen(Qt.PenStyle.NoPen)
        if self._peaks.size == 0 or span <= 0.0:
            pen = QPen(muted)
            pen.setWidthF(1.4)
            painter.setPen(pen)
            side_padding = 12 if not self._compact else 3
            painter.drawLine(
                QPointF(rect.left() + side_padding, center_y),
                QPointF(rect.right() - side_padding, center_y),
            )
            return
        values = aggregate_time_range(
            self._peaks,
            self._peaks_per_second,
            0.0,
            span,
            columns,
        )
        if self._compact and values.size:
            maximum = float(values.max())
            if maximum > 0.01:
                values = np.clip(values / maximum, 0.0, 1.0)
        position_ratio = max(0.0, min(1.0, self._position / span))
        selection_ratio: tuple[float, float] | None = None
        if self._selection is not None:
            selection_ratio = (
                max(0.0, min(1.0, self._selection[0] / span)),
                max(0.0, min(1.0, self._selection[1] / span)),
            )
        max_height = height * (0.70 if self._compact else 0.80)
        min_height = 2.0 if self._compact else 2.6
        for column in range(columns):
            ratio = (column + 0.5) / columns
            if selection_ratio is not None:
                inside = selection_ratio[0] <= ratio <= selection_ratio[1]
                color = accent if inside else QColor(muted)
                if not inside:
                    color.setAlpha(90)
            elif self._live:
                color = accent
            else:
                color = accent if ratio <= position_ratio else muted
            peak = max(0.0, min(1.0, float(values[column])))
            bar_height = max(min_height, peak * max_height)
            x = origin_x + column * pitch + (pitch - bar_width) / 2.0
            painter.setBrush(color)
            painter.drawRoundedRect(
                QRectF(x, center_y - bar_height / 2.0, bar_width, bar_height),
                bar_width / 2.0,
                bar_width / 2.0,
            )
        if selection_ratio is not None:
            x1 = rect.left() + selection_ratio[0] * width
            x2 = rect.left() + selection_ratio[1] * width
            shade = QColor(accent)
            shade.setAlpha(28)
            painter.setBrush(shade)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRect(QRectF(x1, rect.top(), max(1.0, x2 - x1), rect.height()))
            painter.setPen(QPen(accent, 1.5))
            painter.drawLine(QPointF(x1, rect.top()), QPointF(x1, rect.bottom()))
            painter.drawLine(QPointF(x2, rect.top()), QPointF(x2, rect.bottom()))
        if not self._compact and not self._live:
            for offset, _note in self._markers:
                if offset < 0.0 or offset > span:
                    continue
                x = rect.left() + (offset / span) * width
                y = rect.top() + 12.0
                painter.setPen(QPen(QColor(colors["popup"]), 1.6))
                painter.setBrush(accent)
                painter.drawEllipse(QPointF(x, y), 4.8, 4.8)
        if self._interactive and not self._live and self._duration > 0:
            x = rect.left() + max(0.0, min(1.0, self._position / self._duration)) * width
            painter.setPen(QPen(QColor(0, 0, 0, 66), 4.0))
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            painter.setPen(QPen(QColor("#FFFFFF"), 2.0))
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))

    def _seek_from_x(self, x: float) -> None:
        if not self._interactive or self._live or self._duration <= 0.0:
            return
        span = max(1.0, float(self.width()))
        ratio = max(0.0, min(1.0, (x - 0.0) / span))
        target = ratio * self._duration
        self.set_position(target)
        self.seekRequested.emit(target)

    def mousePressEvent(self, event: object) -> None:  # noqa: N802
        if not self._interactive or self._live:
            return
        position = event.position()  # type: ignore[attr-defined]
        if event.button() == Qt.MouseButton.LeftButton:  # type: ignore[attr-defined]
            self._dragging = True
            self._seek_from_x(position.x())
            event.accept()  # type: ignore[attr-defined]

    def mouseMoveEvent(self, event: object) -> None:  # noqa: N802
        if self._dragging:
            position = event.position()  # type: ignore[attr-defined]
            self._seek_from_x(position.x())
            event.accept()  # type: ignore[attr-defined]

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802
        if self._dragging:
            self._dragging = False
            event.accept()  # type: ignore[attr-defined]


class ThemedIconButton(QPushButton):
    """Icon-only or text+icon button that re-renders its icon when the theme changes."""

    def __init__(
        self,
        icon_name: str,
        theme: ThemeManager,
        tooltip: str = "",
        *,
        color_key: str = "text",
        icon_size: int = 18,
        object_name: str = "iconButton",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._theme = theme
        self._color_key = color_key
        self._icon_size = icon_size
        self.setObjectName(object_name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
            self.setAccessibleName(tooltip)
        self.setIconSize(QSize(icon_size, icon_size))
        theme.changed.connect(self._refresh_icon)
        self._refresh_icon()

    @Slot(bool)
    def _refresh_icon(self, _dark: bool = False) -> None:
        color = self._theme.colors()[self._color_key]
        self.setIcon(icon(self._icon_name, color, self._icon_size))
        self.setIconSize(QSize(self._icon_size, self._icon_size))

    def set_icon_name(self, name: str) -> None:
        """Switch the glyph (for example pause to play) while retaining theme-aware color."""

        self._icon_name = name
        self._refresh_icon()

    def refresh_theme(self) -> None:
        """Refresh icon color after a theme update."""

        self._refresh_icon()


def make_badge(text: str, kind: str = "Neutral") -> QLabel:
    """Create a compact status badge (Success, Failed, Warning or Neutral)."""

    badge = QLabel(text)
    badge.setObjectName(f"badge{kind}")
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
    return badge


def make_divider() -> QFrame:
    """Create a 1px horizontal divider following the active theme palette."""

    divider = QFrame()
    divider.setObjectName("divider")
    divider.setFrameShape(QFrame.Shape.NoFrame)
    divider.setFixedHeight(1)
    return divider


def make_label(text: str = "", object_name: str = "", *, wrap: bool = False) -> QLabel:
    """Create a label with an object-name style hook and optional word wrapping."""

    label = QLabel(text)
    if object_name:
        label.setObjectName(object_name)
    label.setWordWrap(wrap)
    return label
