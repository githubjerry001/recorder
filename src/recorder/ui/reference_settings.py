"""Recorder-matched settings page: three expandable cards and an About column."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from recorder import __version__
from recorder.ui.dialogs import show_error, show_info
from recorder.ui.icons import icon
from recorder.ui.reference_widgets import ChoiceGroup, RadioRow, css_color
from recorder.ui.theme import ThemeManager
from recorder.ui.widgets import ThemedIconButton, make_label

if TYPE_CHECKING:
    from recorder.context import RecorderContext
    from recorder.ui.recorder_window import RecorderWindow

LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[3]

_FORMAT_CHOICES = [
    ("AAC (默认)", "aac"),
    ("MP3", "mp3"),
    ("WMA", "wma"),
    ("FLAC（无损）", "flac"),
    ("WAV（无损）", "wav"),
]
_QUALITY_CHOICES = [
    ("自动", "auto"),
    ("最佳(最高质量、更大的文件大小)", "best"),
    ("高(推荐)", "high"),
    ("中等(最小文件大小)", "medium"),
]
_THEME_CHOICES = [
    ("浅色", "light"),
    ("深色", "dark"),
    ("使用系统设置", "system"),
]


class SettingHeaderButton(QAbstractButton):
    """Expander header with 24px icon, semibold title, optional subtitle and chevron."""

    def __init__(
        self,
        icon_name: str,
        title: str,
        subtitle: str,
        theme: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._title = title
        self._subtitle = subtitle
        self._theme = theme
        self._expanded = False
        self._hover = False
        self.setCheckable(False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(82 if subtitle else 61)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(title)
        self.setToolTip(title)
        theme.changed.connect(lambda _dark: self.update())

    def set_expanded(self, expanded: bool) -> None:
        """Expand or collapse the card body."""

        self._expanded = bool(expanded)
        self.update()

    def enterEvent(self, event: object) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)  # type: ignore[arg-type]

    def leaveEvent(self, event: object) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect()).adjusted(0.7, 0.7, -0.7, -0.7)
        fill = css_color(c["card_strong"])
        if self._hover:
            fill = css_color(c["surface_hover"]) if not self._expanded else css_color(c["card_strong"])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, 6.0, 6.0)
        if self._expanded:
            painter.setPen(QPen(css_color(c["text"]), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), 5.0, 5.0)
        icon_color = css_color(c["text"])
        icon(self._icon_name, c["text"], 22).paint(
            painter, QRectF(17.0, (rect.height() - 22.0) / 2.0, 22.0, 22.0).toRect()
        )
        title_font = QFont(self.font())
        title_font.setPixelSize(17)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QPen(icon_color))
        title_rect = QRectF(52.0, 8.0 if self._subtitle else 0.0, rect.width() - 96.0, 28.0 if self._subtitle else rect.height())
        painter.drawText(
            title_rect,
            int(Qt.AlignmentFlag.AlignLeft | (Qt.AlignmentFlag.AlignTop if self._subtitle else Qt.AlignmentFlag.AlignVCenter)),
            self._title,
        )
        if self._subtitle:
            sub_font = QFont(self.font())
            sub_font.setPixelSize(12)
            painter.setFont(sub_font)
            painter.setPen(QPen(css_color(c["text_secondary"])))
            painter.drawText(
                QRectF(52.0, 31.0, rect.width() - 96.0, 22.0),
                int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
                self._subtitle,
            )
        chevron = icon("chevron_up" if self._expanded else "chevron_down", c["text_secondary"], 16)
        chevron.paint(painter, QRectF(rect.width() - 34.0, (rect.height() - 16.0) / 2.0, 16.0, 16.0).toRect())
        if self.hasFocus() and not self._expanded:
            painter.setPen(QPen(css_color(c["text"]), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(1.0, 1.0, -1.0, -1.0), 5.0, 5.0)


class ExpanderCard(QWidget):
    """A white rounded card with one expandable header and a list of radio rows."""

    def __init__(self, header: SettingHeaderButton, rows: list[RadioRow], theme: ThemeManager) -> None:
        super().__init__()
        self._theme = theme
        self.header = header
        self.rows = rows
        self._expanded = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(header)
        self.body = QWidget()
        self.body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        for row in rows:
            body_layout.addWidget(row)
        layout.addWidget(self.body)
        self.body.setVisible(False)
        theme.changed.connect(lambda _dark: self.update())

    def set_expanded(self, expanded: bool) -> None:
        """Toggle visibility of the radio list and update header border."""

        self._expanded = bool(expanded)
        self.header.set_expanded(self._expanded)
        self.body.setVisible(self._expanded)
        self.updateGeometry()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = self._theme.colors()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(css_color(c["subtle_border"]), 1.0))
        painter.setBrush(css_color(c["card_strong"]))
        painter.drawRoundedRect(rect, 6.0, 6.0)


class ReferenceSettingsView(QWidget):
    """The Recorder settings page with the original three expanders and About links."""

    backRequested = Signal()

    def __init__(
        self,
        context: RecorderContext,
        theme: ThemeManager,
        host: RecorderWindow,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.context = context
        self.theme = theme
        self.host = host
        self._loading = False
        self._cards: list[ExpanderCard] = []
        self._build_ui()
        self.refresh_from_settings()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        content = QWidget()
        content.setObjectName("settingsContent")
        self.scroll.setWidget(content)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        body = QWidget()
        content_layout.addWidget(body)
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(70, 35, 128, 30)
        body_layout.setSpacing(0)
        body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        title = make_label("设置", "refSettingsTitle")
        left.addWidget(title)
        left.addSpacing(33)
        left.addWidget(make_label("录音", "refSectionLabel"))
        left.addSpacing(8)
        self.format_group, format_card = self._make_card(
            "folder", "录制格式", "", "format", _FORMAT_CHOICES, self._format_changed
        )
        left.addWidget(format_card)
        left.addSpacing(8)
        self.quality_group, quality_card = self._make_card(
            "volume", "音频质量", "", "quality", _QUALITY_CHOICES, self._quality_changed
        )
        left.addWidget(quality_card)
        left.addSpacing(30)
        left.addWidget(make_label("外观", "refSectionLabel"))
        left.addSpacing(8)
        self.theme_group, theme_card = self._make_card(
            "palette",
            "应用主题",
            "选择要显示的应用主题",
            "theme",
            _THEME_CHOICES,
            self._theme_changed,
        )
        left.addWidget(theme_card)
        left.addStretch(1)
        self._left_layout = left
        body_layout.addLayout(left, 1)
        body_layout.addSpacing(40)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        right.setAlignment(Qt.AlignmentFlag.AlignTop)
        right.addSpacing(63)
        right.addWidget(make_label("关于此应用", "refAboutTitle"))
        right.addSpacing(20)
        version_label = make_label(f"录音机 {__version__}", "")
        version_label.setObjectName("refAboutBody")
        right.addWidget(version_label)
        right.addSpacing(2)
        copyright_label = make_label("© 2026 Recorder。保留所有权利。", "")
        copyright_label.setObjectName("refAboutBody")
        right.addWidget(copyright_label)
        right.addSpacing(18)
        for label, handler in (
            ("软件许可条款", self._open_license),
            ("服务协议", self._open_terms),
            ("隐私声明", self._open_privacy),
            ("第三方软件确认", self._open_third_party),
        ):
            button = QPushButton(label)
            button.setObjectName("referenceLink")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            button.clicked.connect(handler)
            right.addWidget(button, 0, Qt.AlignmentFlag.AlignLeft)
            right.addSpacing(7)
        right.addSpacing(33)
        self.feedback_button = QPushButton("发送反馈")
        self.feedback_button.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.feedback_button.setMinimumHeight(38)
        self.feedback_button.setMinimumWidth(96)
        self.feedback_button.clicked.connect(self._feedback)
        right.addWidget(self.feedback_button, 0, Qt.AlignmentFlag.AlignLeft)
        right.addStretch(1)
        body_layout.addLayout(right, 0)
        # The system Recorder puts Back in the title bar. With the native Qt title bar kept,
        # place the same arrow at the top-left of the page, directly below the system frame.
        self.back_button = ThemedIconButton(
            "back", self.theme, "返回", icon_size=20, object_name="refMoreButton", parent=self
        )
        self.back_button.setFixedSize(38, 38)
        self.back_button.move(6, 2)
        self.back_button.clicked.connect(self.backRequested.emit)
        self.back_button.raise_()

    def _make_card(
        self,
        icon_name: str,
        title: str,
        subtitle: str,
        settings_key: str,
        choices: list[tuple[str, str]],
        on_changed: object,
    ) -> tuple[ChoiceGroup, ExpanderCard]:
        group = ChoiceGroup()
        rows: list[RadioRow] = []
        for label, value in choices:
            row = RadioRow(label, value, self.theme, height=55)
            group.add(row)
            row.clicked.connect(lambda _value, callback=on_changed: callback())  # type: ignore[arg-type]
            rows.append(row)
        header = SettingHeaderButton(icon_name, title, subtitle, self.theme)
        card = ExpanderCard(header, rows, self.theme)
        header.clicked.connect(lambda _checked=False, current=card: self._toggle_card(current))
        setattr(self, f"_{settings_key}_card", card)
        self._cards.append(card)
        return group, card

    def _toggle_card(self, card: ExpanderCard) -> None:
        target_state = not card._expanded  # noqa: SLF001 - owned by this view
        for other in self._cards:
            other.set_expanded(other is card and target_state)
        self.scroll.widget().updateGeometry()
        self.updateGeometry()

    def resizeEvent(self, event: object) -> None:  # noqa: N802
        super().resizeEvent(event)  # type: ignore[arg-type]
        self.back_button.raise_()

    def refresh_from_settings(self) -> None:
        """Load persisted choices into the radio rows without emitting change handlers."""

        self._loading = True
        try:
            settings = self.context.settings_service.current
            self.format_group.select_value(settings.recording_format)
            self.quality_group.select_value(settings.audio_quality)
            self.theme_group.select_value(settings.theme)
        finally:
            self._loading = False
        for card in self._cards:
            card.set_expanded(False)

    def _persist(self, **changes: object) -> bool:
        if self._loading:
            return False
        try:
            settings = self.context.settings_service.update(**changes)
        except Exception as error:
            LOGGER.exception("settings_save_failed")
            show_error(self, "无法保存设置", error)
            self.refresh_from_settings()
            return False
        if "theme" in changes:
            self.theme.apply_mode(settings.theme)
        self.host.settings_changed()
        return True

    def _format_changed(self) -> None:
        row = self.format_group.current
        if row is not None:
            self._persist(recording_format=row.value)

    def _quality_changed(self) -> None:
        row = self.quality_group.current
        if row is not None:
            self._persist(audio_quality=row.value)

    def _theme_changed(self) -> None:
        row = self.theme_group.current
        if row is not None:
            self._persist(theme=row.value)

    def _open_license(self) -> None:
        self._open_local_file(PROJECT_ROOT / "README.md")

    def _open_terms(self) -> None:
        show_info(
            self,
            "服务协议",
            "Recorder 是本地桌面工具，不提供在线账号、云存储或远程处理服务。所有录音与转录结果保存在本机。",
        )

    def _open_privacy(self) -> None:
        show_info(
            self,
            "隐私声明",
            "录音、波形、标记与转录文本默认只保存在本机。首次使用本地转录模型时会下载模型权重，录音不会上传。",
        )

    def _open_third_party(self) -> None:
        self._open_local_file(PROJECT_ROOT / "THIRD_PARTY_NOTICES.md")

    def _open_local_file(self, path: Path) -> None:
        if path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            show_info(self, "文件不可用", f"未找到文档：{path}")

    def _feedback(self) -> None:
        show_info(self, "发送反馈", "当前版本未连接在线反馈服务。请通过项目仓库或维护者提供的渠道提交反馈。")
