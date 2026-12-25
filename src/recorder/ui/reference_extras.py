"""Secondary dialogs: advanced settings, library tools and the transcript workspace."""

from __future__ import annotations

import contextlib
import logging
import threading
import time
import uuid
from bisect import bisect_right
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from recorder.audio.capture import list_input_devices
from recorder.errors import RecorderError
from recorder.models import (
    Recording,
    TranscriptSegment,
    TranscriptStatus,
    format_duration,
    format_size,
)
from recorder.services.files import export_recording, human_datetime, make_safe_filename_stem, trash_recording
from recorder.services.settings import TRANSCRIPTION_LANGUAGE_OPTIONS
from recorder.services.transcribe import incomplete_model_bytes
from recorder.ui.dialogs import confirm, describe_error, show_error, show_info
from recorder.ui.theme import ThemeManager
from recorder.ui.widgets import make_badge

if TYPE_CHECKING:
    from recorder.context import RecorderContext
    from recorder.ui.recorder_window import RecorderWindow

LOGGER = logging.getLogger(__name__)


# =============================================================================
# Advanced settings (hidden behind the right-click / Ctrl+, entry)
# =============================================================================


class AdvancedSettingsDialog(QDialog):
    """Extra local-first options beyond the three Recorder settings expanders."""

    def __init__(self, context: RecorderContext, theme: ThemeManager, host: RecorderWindow) -> None:
        super().__init__(host)
        self.context = context
        self.theme = theme
        self.host = host
        self._loading = False
        self.setWindowTitle("高级设置")
        self.setModal(True)
        self.setMinimumWidth(620)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        title = QLabel("高级设置")
        title.setObjectName("refSettingsTitle")
        root.addWidget(title)
        hint = QLabel("控制保存位置、默认麦克风、降噪和本地转录。更多菜单保持系统录音机原样。")
        hint.setObjectName("secondaryText")
        hint.setWordWrap(True)
        root.addWidget(hint)
        root.addWidget(self._divider())
        root.addWidget(self._path_row())
        root.addWidget(self._divider())
        root.addWidget(self._microphone_row())
        root.addWidget(self._noise_row())
        root.addWidget(self._divider())
        root.addWidget(self._transcription_language_row())
        root.addWidget(self._model_row())
        root.addWidget(self._volume_row())
        root.addWidget(self._divider())
        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = QPushButton("完成")
        close_button.setObjectName("primaryButton")
        close_button.clicked.connect(self.accept)
        footer.addWidget(close_button)
        root.addLayout(footer)
        self._load_values()

    @staticmethod
    def _divider() -> QFrame:
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        return divider

    def _row_label(self, title: str, description: str) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        heading = QLabel(title)
        heading.setObjectName("subsectionTitle")
        layout.addWidget(heading)
        detail = QLabel(description)
        detail.setObjectName("secondaryText")
        detail.setWordWrap(True)
        layout.addWidget(detail)
        return widget

    def _path_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self._row_label("保存位置", "新录音会保存在这里；已有录音不会移动。"))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.path_label = QLabel()
        self.path_label.setObjectName("pathLabel")
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(self.path_label, 1)
        change = QPushButton("更改文件夹")
        change.clicked.connect(self._change_folder)
        row.addWidget(change)
        open_button = QPushButton("打开")
        open_button.clicked.connect(self._open_folder)
        row.addWidget(open_button)
        layout.addLayout(row)
        return wrapper

    def _microphone_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self._row_label("默认麦克风", "新建录音时优先使用的 WASAPI 输入设备。"), 1)
        self.microphone_combo = QComboBox()
        self.microphone_combo.setMinimumWidth(260)
        self.microphone_combo.currentIndexChanged.connect(self._microphone_changed)
        layout.addWidget(self.microphone_combo)
        return wrapper

    def _noise_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self._row_label("自动降噪", "保存录音时由 FFmpeg 进行降噪处理；关闭时保留原始采集声音。"), 1)
        self.noise_checkbox = QCheckBox("保存录音时启用")
        self.noise_checkbox.toggled.connect(self._noise_changed)
        layout.addWidget(self.noise_checkbox)
        return wrapper

    def _transcription_language_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self._row_label("转录语言", "自动检测，或固定为简体中文 / 粤语 / English。"), 1)
        self.language_combo = QComboBox()
        self.language_combo.setMinimumWidth(210)
        for value, label in TRANSCRIPTION_LANGUAGE_OPTIONS:
            self.language_combo.addItem(label, value)
        self.language_combo.currentIndexChanged.connect(self._language_changed)
        layout.addWidget(self.language_combo)
        return wrapper

    def _model_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(
            self._row_label("本地转录模型", "首次使用所选模型需联网下载权重，录音不会上传。模型越大越准确。"),
            1,
        )
        self.model_combo = QComboBox()
        self.model_combo.setMinimumWidth(210)
        for label, value in (
            ("tiny · 最快（约 75 MB）", "tiny"),
            ("base · 均衡（约 145 MB）", "base"),
            ("small · 更准确（约 460 MB）", "small"),
        ):
            self.model_combo.addItem(label, value)
        self.model_combo.currentIndexChanged.connect(self._model_changed)
        layout.addWidget(self.model_combo)
        return wrapper

    def _volume_row(self) -> QWidget:
        wrapper = QWidget()
        layout = QHBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        layout.addWidget(self._row_label("播放音量", "调节当前播放输出音量（不改变系统音量）。"), 1)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setFixedWidth(220)
        self.volume_slider.setValue(int(round(self.host.playback.volume() * 100)))
        self.volume_slider.valueChanged.connect(self._volume_changed)
        layout.addWidget(self.volume_slider)
        return wrapper

    def _load_values(self) -> None:
        self._loading = True
        try:
            settings = self.context.settings_service.current
            self.path_label.setText(settings.save_directory)
            self.noise_checkbox.setChecked(settings.noise_reduction)
            self.microphone_combo.clear()
            self.microphone_combo.addItem("系统默认（跟随 Windows）", None)
            try:
                devices = list_input_devices()
            except Exception:
                devices = []
            for device in devices:
                self.microphone_combo.addItem(
                    device.name + (" · 系统默认" if device.is_default else ""), device.name
                )
            index = self.microphone_combo.findData(settings.default_input_device)
            self.microphone_combo.setCurrentIndex(index if index >= 0 else 0)
            for combo, value in (
                (self.language_combo, settings.transcription_language),
                (self.model_combo, settings.transcription_model),
            ):
                index = combo.findData(value)
                if index >= 0:
                    combo.setCurrentIndex(index)
        finally:
            self._loading = False

    def _update(self, **changes: object) -> bool:
        if self._loading:
            return False
        try:
            self.context.settings_service.update(**changes)
        except Exception as error:
            show_error(self, "无法保存设置", error)
            self._load_values()
            return False
        return True

    def _microphone_changed(self, _index: int) -> None:
        self._update(default_input_device=self.microphone_combo.currentData())

    def _noise_changed(self, checked: bool) -> None:
        self._update(noise_reduction=checked)

    def _language_changed(self, _index: int) -> None:
        self._update(transcription_language=str(self.language_combo.currentData() or "auto"))

    def _model_changed(self, _index: int) -> None:
        self._update(transcription_model=str(self.model_combo.currentData() or "small"))

    def _volume_changed(self, value: int) -> None:
        self.host.playback.set_volume(value / 100.0)

    def _change_folder(self) -> None:
        current = Path(self.context.settings_service.current.save_directory)
        selected = QFileDialog.getExistingDirectory(self, "选择录音保存文件夹", str(current))
        if not selected:
            return
        target = Path(selected).resolve()
        try:
            target.mkdir(parents=True, exist_ok=True)
            probe = target / f".recorder-write-test-{uuid.uuid4().hex[:8]}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as error:
            show_error(self, "无法使用该文件夹", error)
            return
        if self._update(save_directory=str(target)):
            self.path_label.setText(str(target))

    def _open_folder(self) -> None:
        directory = Path(self.context.settings_service.current.save_directory)
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            show_error(self, "无法打开保存文件夹", error)
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory)))


# =============================================================================
# Library tools: search, sort, filter and batch operations
# =============================================================================


class LibraryToolsDialog(QDialog):
    """Search/sort/filter and batch export or deletion without changing the main Recorder layout."""

    def __init__(self, context: RecorderContext, theme: ThemeManager, host: RecorderWindow) -> None:
        super().__init__(host)
        self.context = context
        self.theme = theme
        self.host = host
        self._recordings: list[Recording] = []
        self._selected_ids: set[str] = set()
        self.setWindowTitle("录音库管理")
        self.setModal(True)
        self.resize(860, 650)
        self.setMinimumSize(720, 520)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        title = QLabel("录音库管理")
        title.setObjectName("refSettingsTitle")
        root.addWidget(title)
        hint = QLabel("搜索、排序、筛选与批量导出 / 删除。关闭后返回原录音机布局。")
        hint.setObjectName("secondaryText")
        root.addWidget(hint)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("按录音名称或转录文本搜索")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _text: self.refresh())
        toolbar.addWidget(self.search, 1)
        self.sort_combo = QComboBox()
        self.sort_combo.addItem("录制时间（最新）", "created_desc")
        self.sort_combo.addItem("名称（A → Z）", "name_asc")
        self.sort_combo.addItem("时长（最长）", "duration_desc")
        self.sort_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        toolbar.addWidget(self.sort_combo)
        self.filter_combo = QComboBox()
        self.filter_combo.addItem("全部", None)
        self.filter_combo.addItem("未转录", 0)
        self.filter_combo.addItem("已转录", 1)
        self.filter_combo.addItem("转录失败", 2)
        self.filter_combo.currentIndexChanged.connect(lambda _index: self.refresh())
        toolbar.addWidget(self.filter_combo)
        root.addLayout(toolbar)
        action_row = QHBoxLayout()
        action_row.setSpacing(8)
        self.count_label = QLabel("显示 0 条")
        self.count_label.setObjectName("secondaryText")
        action_row.addWidget(self.count_label)
        action_row.addStretch(1)
        self.select_all_button = QPushButton("全选")
        self.select_all_button.clicked.connect(self._toggle_select_all)
        action_row.addWidget(self.select_all_button)
        self.export_button = QPushButton("批量导出 M4A")
        self.export_button.clicked.connect(self._export_selected)
        action_row.addWidget(self.export_button)
        self.delete_button = QPushButton("批量删除")
        self.delete_button.setObjectName("dangerButton")
        self.delete_button.clicked.connect(self._delete_selected)
        action_row.addWidget(self.delete_button)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.accept)
        action_row.addWidget(close_button)
        root.addLayout(action_row)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget = QWidget()
        self.list_layout = QVBoxLayout(self.list_widget)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(4)
        self.list_layout.addStretch(1)
        self.scroll.setWidget(self.list_widget)
        root.addWidget(self.scroll, 1)
        self.refresh()

    def _clear_layout(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def refresh(self) -> None:
        """Requery the database using the current search, sort and status controls."""

        status = self.filter_combo.currentData()
        try:
            self._recordings = self.context.database.list_recordings(
                search=self.search.text(),
                sort=str(self.sort_combo.currentData() or "created_desc"),
                transcript_status=status,
            )
        except Exception as error:
            show_error(self, "无法加载录音列表", error)
            self._recordings = []
        valid_ids = {recording.id for recording in self._recordings}
        self._selected_ids &= valid_ids
        self._clear_layout()
        if not self._recordings:
            placeholder = QLabel("没有匹配的录音")
            placeholder.setObjectName("secondaryText")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setContentsMargins(0, 60, 0, 60)
            self.list_layout.addWidget(placeholder)
            self.list_layout.addStretch(1)
        else:
            for recording in self._recordings:
                self.list_layout.addWidget(self._make_row(recording))
            self.list_layout.addStretch(1)
        self.count_label.setText(f"显示 {len(self._recordings)} 条 · 已选 {len(self._selected_ids)} 条")
        self.export_button.setEnabled(bool(self._selected_ids))
        self.delete_button.setEnabled(bool(self._selected_ids))
        self.select_all_button.setText(
            "取消全选" if self._recordings and len(self._selected_ids) == len(self._recordings) else "全选"
        )

    def _make_row(self, recording: Recording) -> QWidget:
        frame = QFrame()
        frame.setObjectName("refListItem")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(10)
        checkbox = QCheckBox()
        checkbox.setChecked(recording.id in self._selected_ids)
        checkbox.setToolTip(f"选择 {recording.display_name}")
        checkbox.stateChanged.connect(
            lambda _state, rec_id=recording.id, box=checkbox: self._toggle_one(rec_id, box.isChecked())
        )
        layout.addWidget(checkbox)
        text = QVBoxLayout()
        text.setSpacing(3)
        title = QLabel(recording.display_name)
        title.setObjectName("refListTitle")
        text.addWidget(title)
        status_label = {
            int(TranscriptStatus.SUCCESS): "已转录",
            int(TranscriptStatus.FAILED): "转录失败",
        }.get(int(recording.transcript_status), "未转录")
        meta = QLabel(
            f"{human_datetime(recording.created_at)}  ·  {format_duration(recording.duration)}"
            f"  ·  {recording.format.upper()}  ·  {format_size(recording.file_size)}  ·  {status_label}"
        )
        meta.setObjectName("refListMeta")
        text.addWidget(meta)
        layout.addLayout(text, 1)
        return frame

    def _toggle_one(self, recording_id: str, selected: bool) -> None:
        if selected:
            self._selected_ids.add(recording_id)
        else:
            self._selected_ids.discard(recording_id)
        self.count_label.setText(f"显示 {len(self._recordings)} 条 · 已选 {len(self._selected_ids)} 条")
        self.export_button.setEnabled(bool(self._selected_ids))
        self.delete_button.setEnabled(bool(self._selected_ids))
        self.select_all_button.setText(
            "取消全选" if self._recordings and len(self._selected_ids) == len(self._recordings) else "全选"
        )

    def _toggle_select_all(self) -> None:
        if self._recordings and len(self._selected_ids) == len(self._recordings):
            self._selected_ids.clear()
        else:
            self._selected_ids = {recording.id for recording in self._recordings}
        self.refresh()

    def _export_selected(self) -> None:
        selected = [recording for recording in self._recordings if recording.id in self._selected_ids]
        if not selected:
            return
        directory = QFileDialog.getExistingDirectory(self, "选择批量导出文件夹")
        if not directory:
            return
        target_dir = Path(directory)
        exported: list[Path] = []
        failures: list[str] = []
        A = QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for recording in selected:
                stem = make_safe_filename_stem(recording.display_name)
                candidate = target_dir / f"{stem}.m4a"
                index = 2
                while candidate.exists():
                    candidate = target_dir / f"{stem} ({index}).m4a"
                    index += 1
                try:
                    export_recording(recording, candidate, self.context.ffmpeg)
                    exported.append(candidate)
                except Exception as error:
                    failures.append(f"{recording.display_name}：{describe_error(error)}")
        finally:
            QApplication.restoreOverrideCursor()
        if exported:
            show_info(self, "批量导出完成", f"已导出 {len(exported)} 个 M4A 文件到：\n{target_dir}")
        if failures:
            show_error(self, "部分录音未能导出", "\n".join(failures))
        del A

    def _delete_selected(self) -> None:
        selected = [recording for recording in self._recordings if recording.id in self._selected_ids]
        if not selected:
            return
        if not confirm(
            self,
            f"删除 {len(selected)} 条录音？",
            "选中的录音文件将被移入 Windows 回收站，并从录音库中移除。",
            confirm_text="全部删除",
            destructive=True,
        ):
            return
        failures: list[str] = []
        for recording in selected:
            try:
                trash_recording(self.context.database, recording.id)
                self._selected_ids.discard(recording.id)
            except Exception as error:
                failures.append(f"{recording.display_name}：{describe_error(error)}")
        if failures:
            show_error(self, "部分录音未能删除", "\n".join(failures))
        self.refresh()


# =============================================================================
# Transcript workspace
# =============================================================================


class _TranscriptRow(QFrame):
    clicked = Signal(float)

    def __init__(self, segment: TranscriptSegment, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.segment = segment
        self._active = False
        self.setObjectName("listItem")
        self.setProperty("transcriptActive", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"点击跳转到 {format_duration(segment.start_time)}")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 5, 8, 5)
        layout.setSpacing(10)
        self.time_badge = make_badge(format_duration(segment.start_time), "Neutral")
        self.time_badge.setMinimumWidth(65)
        layout.addWidget(self.time_badge, 0, Qt.AlignmentFlag.AlignTop)
        text = QLabel(segment.text)
        text.setWordWrap(True)
        text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        layout.addWidget(text, 1)

    def set_active(self, active: bool) -> None:
        """Highlight the passage currently under the playback position."""

        active = bool(active)
        if self._active == active:
            return
        self._active = active
        self.setProperty("transcriptActive", active)
        for widget in (self, self.time_badge):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
            widget.update()

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:  # type: ignore[attr-defined]
            self.clicked.emit(self.segment.start_time)
            event.accept()  # type: ignore[attr-defined]
            return
        super().mouseReleaseEvent(event)  # type: ignore[arg-type]


class TranscriptDialog(QDialog):
    """Local offline transcription workspace for the selected recording."""

    seekRequested = Signal(float)
    progressChanged = Signal(float)
    transcriptionFinished = Signal(object)
    transcriptionFailed = Signal(object)

    def __init__(
        self,
        context: RecorderContext,
        theme: ThemeManager,
        recording: Recording,
        host: RecorderWindow,
    ) -> None:
        super().__init__(host)
        self.context = context
        self.theme = theme
        self.host = host
        self.recording_id = recording.id
        self._recording = recording
        self._transcribing = False
        self._thread: threading.Thread | None = None
        self._cancel_event: threading.Event | None = None
        self._started_at: float | None = None
        self._recognition_progress = -1.0
        self._download_seen = False
        self._model_was_cached = True
        self._model_name = ""
        self._rows: list[_TranscriptRow] = []
        self._start_times: list[float] = []
        self._active_row: _TranscriptRow | None = None
        self._position_ms = 0
        self._playback = getattr(host, "playback", None)
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(500)
        self._progress_timer.timeout.connect(self._poll_model_download)
        self.setWindowTitle("转录文本")
        self.setModal(True)
        self.resize(760, 620)
        self.setMinimumSize(640, 500)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(10)
        header = QHBoxLayout()
        header.setSpacing(8)
        title_column = QVBoxLayout()
        title_column.setSpacing(2)
        title = QLabel("转录文本")
        title.setObjectName("refSettingsTitle")
        title_column.addWidget(title)
        self.recording_label = QLabel("")
        self.recording_label.setObjectName("secondaryText")
        title_column.addWidget(self.recording_label)
        header.addLayout(title_column, 1)
        self.cancel_button = QPushButton("取消转录")
        self.cancel_button.clicked.connect(self._cancel_clicked)
        self.cancel_button.setVisible(False)
        header.addWidget(self.cancel_button)
        self.transcribe_button = QPushButton("开始转录")
        self.transcribe_button.setObjectName("primaryButton")
        self.transcribe_button.clicked.connect(self._start_transcription)
        header.addWidget(self.transcribe_button)
        root.addLayout(header)
        self.status_label = QLabel("")
        self.status_label.setObjectName("secondaryText")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("tertiaryText")
        self.progress_label.setVisible(False)
        root.addWidget(self.progress_label)
        self.stack = QStackedWidget()
        placeholder = QWidget()
        placeholder_layout = QVBoxLayout(placeholder)
        placeholder_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.setSpacing(5)
        self.placeholder_title = QLabel("还没有转录文本")
        self.placeholder_title.setObjectName("subsectionTitle")
        self.placeholder_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(self.placeholder_title)
        self.placeholder_hint = QLabel("点击“开始转录”，在本机将录音转为可点击跳转的文字。")
        self.placeholder_hint.setObjectName("secondaryText")
        self.placeholder_hint.setWordWrap(True)
        self.placeholder_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        placeholder_layout.addWidget(self.placeholder_hint)
        self.stack.addWidget(placeholder)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.segments_layout = QVBoxLayout(self.content)
        self.segments_layout.setContentsMargins(0, 0, 4, 0)
        self.segments_layout.setSpacing(2)
        self.scroll.setWidget(self.content)
        self.stack.addWidget(self.scroll)
        root.addWidget(self.stack, 1)
        self._scroll_animation = QPropertyAnimation(self.scroll.verticalScrollBar(), b"value", self)
        self._scroll_animation.setDuration(220)
        self._scroll_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        footer = QHBoxLayout()
        footer.addStretch(1)
        self.copy_button = QPushButton("复制文本")
        self.copy_button.clicked.connect(self._copy_text)
        footer.addWidget(self.copy_button)
        close_button = QPushButton("关闭")
        close_button.clicked.connect(self.reject)
        footer.addWidget(close_button)
        root.addLayout(footer)
        self.progressChanged.connect(self._on_progress)
        self.transcriptionFinished.connect(self._on_finished)
        self.transcriptionFailed.connect(self._on_failed)
        self.finished.connect(self._dialog_closed)
        if self._playback is not None:
            self._playback.positionChanged.connect(self._on_playback_position_changed)
            self._playback.playbackStateChanged.connect(self._on_playback_state_changed)
        self._load_recording()
        self._render()
        if self._playback is not None:
            self._on_playback_position_changed(self._playback.position_ms())

    def _load_recording(self) -> None:
        current = self.context.database.get_recording(self.recording_id)
        if current is not None:
            self._recording = current

    def _render(self) -> None:
        recording = self._recording
        self.recording_label.setText(recording.display_name)
        segments = recording.segments
        state = recording.transcript_state
        self._rows = []
        self._start_times = []
        self._active_row = None
        while self.segments_layout.count():
            item = self.segments_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.copy_button.setEnabled(bool(segments))
        if self._transcribing:
            self.transcribe_button.setEnabled(False)
            self.cancel_button.setVisible(True)
        else:
            self.transcribe_button.setEnabled(True)
            self.cancel_button.setVisible(False)
            self.progress_label.setVisible(False)
            if state == TranscriptStatus.SUCCESS:
                self.transcribe_button.setText("重新转录")
                self.status_label.setText("已在本机完成转录 · 点击文字可跳转到对应音频位置")
            elif state == TranscriptStatus.FAILED:
                self.transcribe_button.setText("重试转录")
                self.status_label.setText("上次转录失败，可点击“重试转录”再次尝试。")
            else:
                self.transcribe_button.setText("开始转录")
                self.status_label.setText("尚未转录 · 使用本地 faster-whisper，录音不会上传")
        if segments:
            self.stack.setCurrentIndex(1)
            for segment in segments:
                row = _TranscriptRow(segment)
                row.clicked.connect(self._on_row_clicked)
                self.segments_layout.addWidget(row)
                self._rows.append(row)
                self._start_times.append(segment.start_time)
            self.segments_layout.addStretch(1)
            self._update_active_row(force_scroll=True, animate=False)
            if self.isVisible():
                QTimer.singleShot(0, self._resync_active_row)
        else:
            self.stack.setCurrentIndex(0)
            self._scroll_animation.stop()
            self.scroll.verticalScrollBar().setValue(0)
            if state == TranscriptStatus.SUCCESS:
                self.placeholder_title.setText("没有识别到语音")
                self.placeholder_hint.setText("录音可能是静音或没有可识别的内容，可点击“重新转录”。")
            elif state == TranscriptStatus.FAILED:
                self.placeholder_title.setText("转录失败")
                self.placeholder_hint.setText("请检查网络与模型下载，然后点击“重试转录”。")
            else:
                self.placeholder_title.setText("还没有转录文本")
                self.placeholder_hint.setText("点击“开始转录”，在本机将录音转为可点击跳转的文字。")

    def _on_row_clicked(self, seconds: float) -> None:
        self.seekRequested.emit(seconds)
        self._position_ms = max(0, int(round(seconds * 1000)))
        self._update_active_row(force_scroll=True)

    def _on_playback_position_changed(self, milliseconds: int) -> None:
        self._position_ms = max(0, int(milliseconds))
        self._update_active_row()

    def _on_playback_state_changed(self, state: object) -> None:
        if state == QMediaPlayer.PlaybackState.StoppedState:
            self._position_ms = 0
            self._update_active_row(force_scroll=True)

    def _resync_active_row(self) -> None:
        self._update_active_row(force_scroll=True)

    def _update_active_row(self, *, force_scroll: bool = False, animate: bool | None = None) -> None:
        """Align the highlighted passage and scroll position with audio playback."""

        if not self._rows:
            return
        seconds = self._position_ms / 1000.0 + 0.001
        index = bisect_right(self._start_times, seconds) - 1
        target = self._rows[index] if index >= 0 else None
        changed = target is not self._active_row
        if changed:
            if self._active_row is not None:
                self._active_row.set_active(False)
            if target is not None:
                target.set_active(True)
            self._active_row = target
        if changed or force_scroll:
            self._scroll_to_row(target, animate=animate)

    def _scroll_target_for(self, row: _TranscriptRow | None) -> int:
        if row is None:
            return 0
        viewport_height = self.scroll.viewport().height()
        row_height = min(row.height(), viewport_height) if viewport_height > 0 else row.height()
        # Keep the spoken passage around the upper third of the reading pane,
        # clamped to the scroll range so the final rows are not cut off.
        target = row.geometry().top() - int(max(0, viewport_height - row_height) * 0.32)
        return max(0, min(target, self.scroll.verticalScrollBar().maximum()))

    def _scroll_to_row(self, row: _TranscriptRow | None, *, animate: bool | None = None) -> None:
        bar = self.scroll.verticalScrollBar()
        target = self._scroll_target_for(row)
        self._scroll_animation.stop()
        if bar.value() == target:
            return
        if animate is None:
            animate = self.isVisible()
        if not animate or not self.scroll.isVisible():
            bar.setValue(target)
            return
        self._scroll_animation.setStartValue(bar.value())
        self._scroll_animation.setEndValue(target)
        self._scroll_animation.start()

    def showEvent(self, event: object) -> None:  # noqa: N802
        super().showEvent(event)  # type: ignore[arg-type]
        QTimer.singleShot(0, self._resync_active_row)

    def _start_transcription(self) -> None:
        if self._transcribing:
            return
        self._load_recording()
        recording = self._recording
        source = Path(recording.file_path)
        if not source.is_file():
            show_error(self, "无法转录", "录音文件不存在，可能已被移动或删除。")
            return
        settings = self.context.settings_service.current
        service = self.context.transcription
        model_cached = bool(service.is_model_cached(settings.transcription_model))
        if not model_cached and not confirm(
            self,
            "下载本地转录模型？",
            f"首次使用“{settings.transcription_model}”模型需要联网下载模型权重（约数百 MB，实际耗时取决于网络）。"
            "录音音频和转录文本只在本机处理，不会上传。是否继续？",
            confirm_text="下载并开始转录",
            cancel_text="取消",
        ):
            return
        self._transcribing = True
        self._cancel_event = threading.Event()
        self._started_at = time.monotonic()
        self._recognition_progress = -1.0
        self._download_seen = False
        self._model_was_cached = model_cached
        self._model_name = settings.transcription_model
        self.progress_label.setVisible(True)
        self._poll_model_download()
        self._progress_timer.start()
        self.status_label.setText("正在本机转录，请稍候…")
        self._render()
        self.cancel_button.setEnabled(True)
        force = recording.transcript_state == TranscriptStatus.SUCCESS
        cancel_event = self._cancel_event
        self._thread = threading.Thread(
            target=self._worker,
            args=(service, recording, settings, force, cancel_event),
            name="recorder-transcribe-dialog",
            daemon=True,
        )
        self._thread.start()

    def _worker(
        self,
        service: object,
        recording: Recording,
        settings: object,
        force: bool,
        cancel_event: threading.Event,
    ) -> None:
        """Run the model on a daemon thread; the bound method keeps this dialog alive until done."""

        try:
            result = service.transcribe(  # type: ignore[attr-defined]
                recording.id,
                settings,
                progress_callback=self.progressChanged.emit,
                cancel_event=cancel_event,
                force=force,
            )
        except Exception as error:
            self.transcriptionFailed.emit(error)
        else:
            self.transcriptionFinished.emit(result)

    def _on_progress(self, progress: float) -> None:
        if self._transcribing:
            self._recognition_progress = progress
            self._progress_timer.stop()
            self.progress_label.setText(f"本地识别进度约 {int(max(0.0, min(1.0, progress)) * 100)}%")

    def _poll_model_download(self) -> None:
        if not self._transcribing or self._started_at is None or self._recognition_progress >= 0:
            return
        if self._cancel_event is not None and self._cancel_event.is_set():
            self.progress_label.setText("已请求取消本地转录，正在停止…")
            return
        elapsed = max(0, int(time.monotonic() - self._started_at))
        minutes, seconds = divmod(elapsed, 60)
        waited = f"{minutes}:{seconds:02d}"
        downloaded = incomplete_model_bytes(self.context.transcription.models_dir)
        if downloaded > 0:
            self._download_seen = True
            self.progress_label.setText(
                f"正在下载本地转录模型“{self._model_name}”：已下载 {format_size(downloaded)}，"
                f"已等待 {waited}。首次下载可能需要数分钟，请保持窗口打开。"
            )
        elif self._download_seen:
            self.progress_label.setText("模型已下载，正在加载模型并识别语音…")
        elif not self._model_was_cached:
            self.progress_label.setText(
                f"正在下载本地转录模型“{self._model_name}”… 已等待 {waited}。"
                "正在接收模型数据，完成前无法显示百分比，请保持窗口打开。"
            )
        else:
            self.progress_label.setText(f"正在加载本地模型并识别… 已等待 {waited}。")

    def _on_finished(self, _result: object) -> None:
        self._transcribing = False
        self._cancel_event = None
        self._started_at = None
        self._progress_timer.stop()
        self._load_recording()
        self._render()

    def _on_failed(self, error: object) -> None:
        self._transcribing = False
        self._cancel_event = None
        self._started_at = None
        self._progress_timer.stop()
        self._load_recording()
        self._render()
        if isinstance(error, RecorderError) and error.code == "transcription_cancelled":
            self.status_label.setText("已取消转录")
        else:
            show_error(self, "转录失败", error if isinstance(error, Exception) else str(error))

    def _cancel_clicked(self) -> None:
        if self._cancel_event is not None:
            self._cancel_event.set()
            self.cancel_button.setEnabled(False)
            self.status_label.setText("正在取消转录…")

    def _copy_text(self) -> None:
        self._load_recording()
        text = "\n".join(segment.text for segment in self._recording.segments).strip()
        if not text:
            return
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text)
            self.status_label.setText("转录文本已复制到剪贴板")

    def _dialog_closed(self, _result: int = 0) -> None:
        self._progress_timer.stop()
        if self._cancel_event is not None:
            self._cancel_event.set()
        self._scroll_animation.stop()
        if self._playback is not None:
            for signal, slot in (
                (self._playback.positionChanged, self._on_playback_position_changed),
                (self._playback.playbackStateChanged, self._on_playback_state_changed),
            ):
                with contextlib.suppress(RuntimeError, TypeError):
                    signal.disconnect(slot)
            self._playback = None

    def closeEvent(self, event: object) -> None:  # noqa: N802
        self._dialog_closed()
        super().closeEvent(event)  # type: ignore[arg-type]
