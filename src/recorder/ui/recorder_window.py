"""Single-window Recorder UI matching the installed Windows 11 Recorder layout."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Slot
from PySide6.QtGui import (
    QAction,
    QFont,
    QFontDatabase,
    QKeySequence,
    QShortcut,
)
from PySide6.QtMultimedia import QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from recorder.audio.capture import (
    AudioCapture,
    CaptureResult,
    CaptureState,
    list_input_devices,
    select_input_device,
)
from recorder.audio.playback import PlaybackController
from recorder.audio.waveform import compute_waveform
from recorder.context import RecorderContext
from recorder.errors import (
    AudioDeviceError,
    DiskSpaceError,
    RecorderError,
    RecordingNotFoundError,
)
from recorder.models import Marker, Recording, WaveformData, format_duration
from recorder.services.files import (
    MIN_FREE_BYTES_TO_START,
    check_name_conflict,
    ensure_disk_space,
    export_recording,
    finalize_recording,
    import_recording_file,
    make_safe_filename_stem,
    remove_capture_cache,
    rename_recording,
    scan_directory,
    trash_recording,
    validate_display_name,
)
from recorder.services.recovery import (
    OrphanSession,
    discard_session,
    find_orphan_sessions,
    recover_session,
)
from recorder.ui.async_task import TaskRunner
from recorder.ui.dialogs import (
    TextEntryDialog,
    TrimDialog,
    confirm,
    describe_error,
    show_error,
    show_info,
)
from recorder.ui.icons import icon, make_app_icon
from recorder.ui.mica import enable_mica, set_window_dark
from recorder.ui.reference_settings import ReferenceSettingsView
from recorder.ui.reference_widgets import (
    ArcSpinner,
    DeviceButton,
    ElidedLabel,
    PlayCircleButton,
    RecordCircleButton,
    ReferenceListItem,
    ReferenceWaveform,
    TextChevronButton,
    format_clock_centis,
)
from recorder.ui.theme import ThemeManager
from recorder.ui.widgets import ThemedIconButton

LOGGER = logging.getLogger(__name__)
SPEED_OPTIONS = (0.25, 0.5, 1.0, 1.5, 2.0, 4.0)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(slots=True)
class _PendingSave:
    result: CaptureResult
    started_at_local: datetime
    markers: list[tuple[float, str]]
    noise_reduction: bool
    recording_format: str
    audio_quality: str
    recording_id: str


class RecorderWindow(QMainWindow):
    """Main Recorder window: sidebar library + waveform canvas + persistent playback bar."""

    def __init__(self, context: RecorderContext, theme: ThemeManager) -> None:
        super().__init__()
        self.context = context
        self.theme = theme
        self.tasks = TaskRunner(self, max_threads=3)
        self.playback = PlaybackController(self)
        self._capture = AudioCapture(context.paths.cache)
        self._mode = "library"  # library, recording, settings
        self._selected_id: str | None = None
        self._recording: Recording | None = None
        self._markers: list[Marker] = []
        self._waveform_data: WaveformData | None = None
        self._duration = 0.0
        self._speed = 1.0
        self._devices: list[Any] = []
        self._library_items: dict[str, ReferenceListItem] = {}
        self._recordings: list[Recording] = []
        self._save_context: _PendingSave | None = None
        self._draft_markers: list[tuple[float, str]] = []
        self._started_at_local: datetime | None = None
        self._recording_paused = False
        self._busy = False
        self._share_available = False
        self._markers_flyout: QFrame | None = None
        self._backdrop_initialized = False
        self._mica_enabled = False
        self._startup_done = False
        self._load_generation = 0
        self._record_timer = QTimer(self)
        self._record_timer.setInterval(60)
        self._record_timer.timeout.connect(self._record_tick)
        self._disk_timer = QTimer(self)
        self._disk_timer.setInterval(5000)
        self._disk_timer.timeout.connect(self._check_disk_space)
        self._device_poll_timer = QTimer(self)
        self._device_poll_timer.setInterval(5000)
        self._device_poll_timer.timeout.connect(self._poll_input_devices)
        self._media_devices = QMediaDevices(self)
        self._media_devices.audioInputsChanged.connect(self._on_audio_inputs_changed)
        self.setObjectName("mainWindow")
        self.setWindowTitle("录音机")
        self.setWindowIcon(make_app_icon())
        # With the 0.8 effective Qt scale set in app.main(), this yields an outer window of
        # 2048x1343 at 200% system scaling, matching Windows Recorder's default window size.
        self.resize(1277, 802)
        self.setMinimumSize(1000, 680)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._build_ui()
        self._connect_playback()
        self._install_shortcuts()
        self.theme.changed.connect(self._theme_changed)
        self._refresh_static_icons()
        self.mic_button.set_text("正在查找麦克风…")
        self.refresh_library()

    # ------------------------------------------------------------------ UI setup

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.stack = QStackedWidget()
        root_layout.addWidget(self.stack)

        self.library_page = QWidget()
        library_layout = QVBoxLayout(self.library_page)
        library_layout.setContentsMargins(0, 0, 0, 0)
        library_layout.setSpacing(0)
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        body_layout.addWidget(self._build_sidebar())
        body_layout.addWidget(self._build_right_panel(), 1)
        library_layout.addWidget(body, 1)
        self.bottom_bar = self._build_bottom_bar()
        library_layout.addWidget(self.bottom_bar)
        self.stack.addWidget(self.library_page)

        # The settings view is heavy (three cards, scroll areas and many labels) and is not
        # visible on launch. Build it on first use so startup only constructs the library view.
        self.settings_view: ReferenceSettingsView | None = None
        self.stack.setCurrentWidget(self.library_page)

    def _build_sidebar(self) -> QFrame:
        self.sidebar = QFrame()
        self.sidebar.setObjectName("refSidebar")
        self.sidebar.setFixedWidth(330)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)
        import_row = QHBoxLayout()
        import_row.setContentsMargins(12, 8, 16, 0)
        import_row.setSpacing(0)
        self.import_button = QPushButton("导入文件")
        self.import_button.setObjectName("importButton")
        self.import_button.setIconSize(QSize(18, 18))
        self.import_button.setFixedSize(137, 48)
        self.import_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.import_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.import_button.setToolTip("导入文件")
        self.import_button.clicked.connect(self._import_files)
        import_row.addWidget(self.import_button)
        import_row.addStretch(1)
        sidebar_layout.addLayout(import_row)
        sidebar_layout.addSpacing(16)

        self.sidebar_stack = QStackedWidget()
        self.sidebar_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.list_scroll = QScrollArea()
        self.list_scroll.setWidgetResizable(True)
        self.list_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_container = QWidget()
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(15, 0, 17, 10)
        self.list_layout.setSpacing(8)
        self.list_layout.addStretch(1)
        self.list_scroll.setWidget(self.list_container)
        self.sidebar_stack.addWidget(self.list_scroll)
        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(24, 0, 24, 40)
        empty_layout.setSpacing(0)
        empty_layout.addStretch(1)
        self.empty_library_label = QLabel("开始录制\n以创建文件")
        self.empty_library_label.setObjectName("refEmptyLibrary")
        self.empty_library_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_layout.addWidget(self.empty_library_label)
        empty_layout.addStretch(1)
        self.sidebar_stack.addWidget(empty_page)
        sidebar_layout.addWidget(self.sidebar_stack, 1)
        return self.sidebar

    def _build_right_panel(self) -> QWidget:
        self.right_panel = QFrame()
        self.right_panel.setObjectName("rightPanel")
        self.right_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        self.right_header = QWidget()
        self.right_header.setFixedHeight(78)
        header_layout = QHBoxLayout(self.right_header)
        header_layout.setContentsMargins(30, 0, 20, 14)
        header_layout.setSpacing(6)
        self.title_label = ElidedLabel("")
        self.title_label.setObjectName("refRecordingTitle")
        self.title_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        header_layout.addWidget(self.title_label, 1)
        self.status_container = QWidget()
        status_layout = QHBoxLayout(self.status_container)
        status_layout.setContentsMargins(0, 0, 0, 0)
        status_layout.setSpacing(6)
        self.arc_spinner = ArcSpinner(self.theme)
        status_layout.addWidget(self.arc_spinner)
        self.status_label = QLabel("播放就绪...")
        self.status_label.setObjectName("refStatus")
        status_layout.addWidget(self.status_label)
        header_layout.addWidget(self.status_container, 0, Qt.AlignmentFlag.AlignVCenter)
        header_layout.addSpacing(6)
        self.share_button = ThemedIconButton(
            "share", self.theme, "共享录音", icon_size=20, object_name="refMoreButton", parent=self
        )
        self.share_button.setFixedSize(38, 38)
        self.share_button.clicked.connect(self._share_selected)
        header_layout.addWidget(self.share_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.more_button = ThemedIconButton(
            "more", self.theme, "更多录制选项", icon_size=20, object_name="refMoreButton", parent=self
        )
        self.more_button.setFixedSize(38, 38)
        self.more_button.clicked.connect(self._show_more_menu)
        header_layout.addWidget(self.more_button, 0, Qt.AlignmentFlag.AlignVCenter)
        right_layout.addWidget(self.right_header)
        self.waveform = ReferenceWaveform(self.theme)
        self.waveform.seekRequested.connect(self._on_waveform_seek)
        right_layout.addWidget(self.waveform, 1)
        return self.right_panel

    def _timer_font(self) -> QFont:
        families_available = set(QFontDatabase.families())
        families = [
            family
            for family in ("Segoe UI Variable Display", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei")
            if family in families_available
        ]
        font = QFont()
        if families:
            font.setFamilies(families)
        font.setPixelSize(24)
        return font

    def _build_bottom_bar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("refBottomBar")
        bar.setFixedHeight(101)
        layout = QHBoxLayout(bar)
        self.bottom_bar_layout = layout
        layout.setContentsMargins(30, 0, 37, 0)
        layout.setSpacing(0)

        def spacer(width: int, visible: bool = True) -> QWidget:
            widget = QWidget()
            widget.setFixedWidth(width)
            widget.setVisible(visible)
            layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignVCenter)
            return widget

        self.mic_button = DeviceButton(self.theme)
        self.mic_button.clicked.connect(self._show_device_menu)
        layout.addWidget(self.mic_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.left_flex_spacer = QWidget()
        layout.addWidget(self.left_flex_spacer, 23)
        self.record_button = RecordCircleButton(self.theme)
        self.record_button.clicked.connect(self._record_clicked)
        layout.addWidget(self.record_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.normal_record_spacer = spacer(15)
        self.recording_record_gap = spacer(42, visible=False)
        self.time_group = QWidget()
        self.time_group.setFixedWidth(262)
        time_layout = QHBoxLayout(self.time_group)
        time_layout.setContentsMargins(0, 0, 0, 0)
        time_layout.setSpacing(5)
        timer_font = self._timer_font()
        self.current_time_label = QLabel("00:00:00.00")
        self.current_time_label.setObjectName("refTimerCurrent")
        self.current_time_label.setFont(timer_font)
        self.current_time_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        time_layout.addWidget(self.current_time_label)
        self.timer_slash_label = QLabel("/")
        self.timer_slash_label.setObjectName("refTimerSlash")
        self.timer_slash_label.setFont(timer_font)
        time_layout.addWidget(self.timer_slash_label)
        self.total_time_label = QLabel("00:00:00")
        self.total_time_label.setObjectName("refTimerTotal")
        self.total_time_label.setFont(timer_font)
        self.total_time_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        time_layout.addWidget(self.total_time_label)
        time_layout.addStretch(1)
        layout.addWidget(self.time_group, 0, Qt.AlignmentFlag.AlignVCenter)
        self.normal_time_spacer = spacer(14)
        self.recording_time_gap = spacer(44, visible=False)
        self.play_button = PlayCircleButton(self.theme)
        self.play_button.clicked.connect(self._play_clicked)
        layout.addWidget(self.play_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.normal_play_spacer = spacer(40)
        self.restart_button = ThemedIconButton(
            "skip_back", self.theme, "跳转到开始", icon_size=30, object_name="refMoreButton", parent=self
        )
        self.restart_button.setFixedSize(38, 38)
        self.restart_button.clicked.connect(self._restart_playback)
        layout.addWidget(self.restart_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.right_flex_spacer = QWidget()
        layout.addWidget(self.right_flex_spacer, 12)
        self.recording_lead_spacer = QWidget()
        self.recording_lead_spacer.setFixedWidth(82)
        self.recording_lead_spacer.setVisible(False)
        layout.addWidget(self.recording_lead_spacer, 0, Qt.AlignmentFlag.AlignVCenter)
        self.speed_button = TextChevronButton(self.theme, "1 ×")
        self.speed_button.clicked.connect(self._show_speed_menu)
        layout.addWidget(self.speed_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.normal_speed_spacer = spacer(30)
        self.marker_button = QPushButton("标记")
        self.marker_button.setObjectName("refFlatButton")
        self.marker_button.setProperty("markerAction", "true")
        self.marker_button.setIconSize(QSize(24, 24))
        self.marker_button.setFixedHeight(38)
        self.marker_button.setMinimumWidth(78)
        self.marker_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.marker_button.setToolTip("标记录制内容")
        self.marker_button.clicked.connect(self._marker_clicked)
        layout.addWidget(self.marker_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.normal_marker_chevron_spacer = spacer(17)
        self.marker_chevron_button = ThemedIconButton(
            "chevron_down", self.theme, "查看标记", icon_size=16, object_name="refMoreButton", parent=self
        )
        self.marker_chevron_button.setFixedSize(28, 38)
        self.marker_chevron_button.clicked.connect(self._show_markers_flyout)
        layout.addWidget(self.marker_chevron_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.recording_tail_spacer = QWidget()
        self.recording_tail_spacer.setFixedWidth(66)
        self.recording_tail_spacer.setVisible(False)
        layout.addWidget(self.recording_tail_spacer, 0, Qt.AlignmentFlag.AlignVCenter)
        return bar

    def _apply_bottom_bar_mode(self, recording: bool) -> None:
        """Use the compact transport spacing in recording mode and the full one in library mode."""

        for widget in (
            self.normal_record_spacer,
            self.normal_time_spacer,
            self.normal_play_spacer,
            self.normal_speed_spacer,
            self.normal_marker_chevron_spacer,
        ):
            widget.setVisible(not recording)
        self.recording_record_gap.setVisible(recording)
        self.recording_time_gap.setVisible(recording)
        self.recording_lead_spacer.setVisible(False)
        self.recording_tail_spacer.setVisible(False)
        self.bottom_bar_layout.setContentsMargins(30, 0, 16 if recording else 37, 0)
        self.bottom_bar_layout.setStretchFactor(self.left_flex_spacer, 18 if recording else 23)
        self.bottom_bar_layout.setStretchFactor(self.right_flex_spacer, 34 if recording else 12)
        self.time_group.setFixedWidth(160 if recording else 262)
        for label in (self.current_time_label, self.timer_slash_label, self.total_time_label):
            label.setProperty("recording", bool(recording))
            label.style().unpolish(label)
            label.style().polish(label)
            label.updateGeometry()

    def _refresh_static_icons(self, _dark: bool = False) -> None:
        colors = self.theme.colors()
        self.import_button.setIcon(icon("plus", colors["text"], 18))
        self.marker_button.setIcon(icon("pin", colors["text"], 20))
        self._apply_share_icon()

    def _apply_share_icon(self) -> None:
        color = self.theme.colors()["text" if self._share_available else "text_disabled"]
        self.share_button.setIcon(icon("share", color, 20))

    def _set_share_available(self, available: bool) -> None:
        self._share_available = bool(available)
        self.share_button.setEnabled(self._share_available)
        self._apply_share_icon()

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._open_library_tools)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self._open_transcript_dialog)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self._open_advanced_settings)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self._export_selected)

    # ----------------------------------------------------------- window backdrop

    def showEvent(self, event: QEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._backdrop_initialized:
            self._backdrop_initialized = True
            QTimer.singleShot(0, self._initialize_backdrop)
            # Enumerating WASAPI endpoints imports PortAudio and may take a few hundred ms.
            # Let the first frame paint with its complete layout and resolve the device shortly after.
            QTimer.singleShot(300, self._refresh_mic_button)
            self._device_poll_timer.start()
        if not self._startup_done:
            self._startup_done = True
            QTimer.singleShot(240, self._post_start)

    def _initialize_backdrop(self) -> None:
        if os.environ.get("RECORDER_DISABLE_MICA") == "1":
            self._mica_enabled = False
            self._update_root_background()
            return
        self._mica_enabled = enable_mica(int(self.winId()), dark=self.theme.dark)
        self._update_root_background()

    def _update_root_background(self) -> None:
        root = self.centralWidget()
        if root is None:
            return
        if self._mica_enabled:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            root.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            root.setStyleSheet("")
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            root.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            color = self.theme.colors()["window"]
            root.setStyleSheet(f"QWidget#root {{ background-color: {color}; }}")

    def _theme_changed(self, dark: bool) -> None:
        if self._mica_enabled and sys.platform == "win32":
            set_window_dark(int(self.winId()), dark)
        self._update_root_background()
        self._refresh_static_icons(dark)

    # --------------------------------------------------------------- startup work

    def _ensure_save_directory(self) -> Path:
        try:
            return self.context.settings_service.ensure_save_directory()
        except OSError as error:
            LOGGER.warning("save_directory_unavailable error=%s", type(error).__name__)
            return Path(self.context.settings_service.current.save_directory)

    def _post_start(self) -> None:
        save_directory = self._ensure_save_directory()
        database = self.context.database
        ffmpeg = self.context.ffmpeg
        self.tasks.submit(
            lambda: scan_directory(database, save_directory, ffmpeg),
            on_success=self._scan_finished,
            on_error=lambda error: LOGGER.warning("startup_scan_failed error=%s", type(error).__name__),
        )
        try:
            orphans = find_orphan_sessions(self.context.paths.cache)
        except Exception:
            LOGGER.exception("startup_orphan_scan_failed")
            orphans = []
        if orphans:
            QTimer.singleShot(80, lambda sessions=orphans: self._prompt_orphans(sessions))

    def _scan_finished(self, imported: object) -> None:
        if imported and self._mode == "library":
            self.refresh_library(self._selected_id)

    def _prompt_orphans(self, orphans: list[OrphanSession]) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("录音机")
        box.setText(f"发现 {len(orphans)} 段未完成的录音")
        sample = "、".join(session.created_at_local.strftime("%m-%d %H:%M") for session in orphans[:3])
        suffix = " 等" if len(orphans) > 3 else ""
        box.setInformativeText(
            f"录制时间：{sample}{suffix}。\n上次应用可能意外退出；缓存中的 WAV 仍可恢复为正常录音。是否现在恢复？"
        )
        restore_button = box.addButton("恢复录音", QMessageBox.ButtonRole.AcceptRole)
        later_button = box.addButton("稍后处理", QMessageBox.ButtonRole.RejectRole)
        discard_button = box.addButton("丢弃缓存", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(restore_button)
        box.setEscapeButton(later_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is restore_button:
            self._recover_orphans(orphans)
        elif clicked is discard_button and confirm(
            self,
            "丢弃未完成的录音？",
            f"将删除 {len(orphans)} 段未完成录音的缓存 WAV，此操作无法恢复。",
            confirm_text="丢弃缓存",
            destructive=True,
        ):
            for session in orphans:
                discard_session(session)
            LOGGER.info("orphan_sessions_discarded count=%s", len(orphans))

    def _recover_orphans(self, orphans: list[OrphanSession]) -> None:
        database = self.context.database
        ffmpeg = self.context.ffmpeg
        save_directory = self._ensure_save_directory()
        self.setCursor(Qt.CursorShape.WaitCursor)

        def work() -> tuple[list[Recording], list[str]]:
            recovered: list[Recording] = []
            failures: list[str] = []
            for session in orphans:
                try:
                    recovered.append(
                        recover_session(
                            session, database=database, ffmpeg=ffmpeg, save_directory=save_directory
                        )
                    )
                except Exception as error:
                    LOGGER.exception("orphan_session_recovery_failed session_id=%s", session.session_id)
                    failures.append(f"{session.created_at_local:%Y-%m-%d %H:%M}：{describe_error(error)}")
            return recovered, failures

        self.tasks.submit(
            work,
            on_success=self._recovery_finished,
            on_error=lambda error: self._recovery_request_failed(error),
        )

    def _recovery_finished(self, result: tuple[list[Recording], list[str]]) -> None:
        self.unsetCursor()
        recovered, failures = result
        if self._mode == "library":
            self.refresh_library(self._selected_id)
        if recovered:
            show_info(self, "录音已恢复", f"已恢复 {len(recovered)} 段未完成的录音，可在录音列表中查看。")
        if failures:
            show_error(self, "部分录音未能恢复", "\n".join(failures))

    def _recovery_request_failed(self, error: Exception) -> None:
        self.unsetCursor()
        show_error(self, "恢复录音失败", error)

    # ------------------------------------------------------------- library state

    def _clear_library_layout(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.list_layout.addStretch(1)
        self._library_items.clear()

    def refresh_library(self, select_id: str | None = None) -> None:
        """Reload recordings, rebuild the side list and select the requested or first entry."""

        if self._mode == "recording":
            return
        try:
            recordings = self.context.database.list_recordings()
        except Exception as error:
            LOGGER.exception("library_refresh_failed")
            show_error(self, "无法加载录音列表", error)
            recordings = []
        self._recordings = recordings
        if not self._recordings:
            self._clear_library_layout()
            self.sidebar_stack.setCurrentIndex(1)
            self._select_recording(None, force=True)
            return
        self.sidebar_stack.setCurrentIndex(0)
        self._clear_library_layout()
        # Remove the trailing stretch while inserting rows, then restore it.
        stretch_item = self.list_layout.takeAt(self.list_layout.count() - 1)
        del stretch_item
        for recording in self._recordings:
            item = ReferenceListItem(recording, self.theme)
            item.clicked.connect(self._on_sidebar_item_clicked)
            item.contextRequested.connect(self._show_item_context_menu)
            self.list_layout.addWidget(item)
            self._library_items[recording.id] = item
        self.list_layout.addStretch(1)
        valid_ids = {recording.id for recording in self._recordings}
        target = select_id if select_id in valid_ids else self._selected_id if self._selected_id in valid_ids else self._recordings[0].id
        self._select_recording(target, force=True)

    def _on_sidebar_item_clicked(self, recording: Recording) -> None:
        self._select_recording(recording.id)

    def _update_item_selection(self) -> None:
        for recording_id, widget in self._library_items.items():
            widget.set_selected(recording_id == self._selected_id)

    def _select_recording(self, recording_id: str | None, *, force: bool = False) -> None:
        if not force and recording_id == self._selected_id:
            return
        self._close_markers_flyout()
        self._selected_id = recording_id
        self._update_item_selection()
        if recording_id is None:
            self._clear_selection_contents()
            return
        recording = self.context.database.get_recording(recording_id)
        if recording is None:
            show_error(self, "无法打开录音", RecordingNotFoundError(recording_id))
            self.refresh_library(None)
            return
        self._recording = recording
        self._duration = float(recording.duration)
        self._load_generation += 1
        generation = self._load_generation
        self._markers = self.context.database.list_markers(recording.id)
        self._waveform_data = self.context.database.get_waveform(recording.id)
        source = Path(recording.file_path)
        file_exists = source.is_file()
        self.title_label.setFullText(recording.display_name)
        self.title_label.setToolTip(recording.display_name)
        self.status_container.setVisible(True)
        self.status_label.setText("正在加载预览..." if file_exists else "找不到录音文件")
        self.arc_spinner.set_loading(file_exists)
        if self._waveform_data is not None:
            self.waveform.set_loaded(
                self._waveform_data.peaks, self._duration, self._waveform_data.peaks_per_second
            )
        else:
            self.waveform.set_loaded([], self._duration, 100)
        self.waveform.set_markers(self._markers)
        self.waveform.set_position(0.0)
        self._speed = 1.0
        self.speed_button.set_text("1 ×")
        self.playback.set_rate(1.0)
        self.playback.set_volume(0.8)
        self._set_timer_values(0.0, self._duration)
        self.play_button.set_mode("play", outlined=False)
        self._set_transport_enabled(file_exists)
        self._set_share_available(file_exists)
        if file_exists:
            self.playback.load(source)
        else:
            self.playback.unload()
            self._refresh_timer_dim()
            return
        self._refresh_timer_dim()
        if self._waveform_data is None:
            self._start_waveform_compute(recording)
        else:
            QTimer.singleShot(320, lambda rid=recording.id, gen=generation: self._mark_ready(rid, gen))

    def _clear_selection_contents(self) -> None:
        self._recording = None
        self._duration = 0.0
        self._markers = []
        self._waveform_data = None
        self._load_generation += 1
        self.title_label.setFullText("")
        self.status_container.setVisible(False)
        self.arc_spinner.set_loading(False)
        self.waveform.clear_for_empty()
        self.playback.unload()
        self.play_button.set_mode("play", outlined=False)
        self._speed = 1.0
        self.speed_button.set_text("1 ×")
        self._set_timer_values(0.0, 0.0)
        self._set_transport_enabled(False)
        self._set_share_available(False)
        self._refresh_timer_dim()

    def _start_waveform_compute(self, recording: Recording) -> None:
        ffmpeg = self.context.ffmpeg
        database = self.context.database
        try:
            path = str(recording.file_path)
        except Exception:
            return

        def work() -> WaveformData:
            data = compute_waveform(path, ffmpeg.executable)
            database.set_waveform(recording.id, data)
            return data

        self.tasks.submit(
            work,
            on_success=lambda data, rid=recording.id, gen=self._load_generation: self._waveform_computed(rid, gen, data),
            on_error=lambda error, rid=recording.id, gen=self._load_generation: self._waveform_compute_failed(rid, gen, error),
        )

    def _waveform_computed(self, recording_id: str, generation: int, data: WaveformData) -> None:
        if self._mode != "library" or self._selected_id != recording_id or generation != self._load_generation:
            return
        self._waveform_data = data
        self.waveform.set_loaded(data.peaks, self._duration, data.peaks_per_second)
        self.waveform.set_markers(self._markers)
        self.waveform.set_position(self.playback.position_ms() / 1000.0)
        self._mark_ready(recording_id, generation)

    def _waveform_compute_failed(self, recording_id: str, generation: int, error: Exception) -> None:
        if self._mode != "library" or self._selected_id != recording_id or generation != self._load_generation:
            return
        LOGGER.warning("waveform_compute_failed recording_id=%s error=%s", recording_id, type(error).__name__)
        self.arc_spinner.set_loading(False)
        self.status_label.setText("无法加载波形预览")

    def _mark_ready(self, recording_id: str, generation: int) -> None:
        if self._mode != "library" or self._selected_id != recording_id or generation != self._load_generation:
            return
        if self._recording is None or not Path(self._recording.file_path).is_file():
            return
        self.status_label.setText("播放就绪...")
        self.arc_spinner.set_loading(False)

    def _set_transport_enabled(self, enabled: bool) -> None:
        self.play_button.setEnabled(enabled)
        self.restart_button.setEnabled(enabled)
        self.speed_button.setEnabled(enabled)
        self.marker_button.setEnabled(enabled)
        self.marker_chevron_button.setEnabled(enabled)
        self.record_button.setEnabled(True)

    def _set_timer_values(self, current: float, total: float) -> None:
        self.current_time_label.setText(format_clock_centis(current))
        self.total_time_label.setText(format_duration(total))

    def _refresh_timer_dim(self) -> None:
        if self._mode == "recording":
            current_dim = self._recording_paused
            total_dim = True
        else:
            current_dim = not self.playback.is_playing() and self.playback.position_ms() <= 0
            total_dim = self._recording is None
        for label, dim in (
            (self.current_time_label, current_dim),
            (self.timer_slash_label, total_dim),
            (self.total_time_label, total_dim),
        ):
            if label.property("dim") != dim:
                label.setProperty("dim", dim)
                label.style().unpolish(label)
                label.style().polish(label)
                label.update()

    # ------------------------------------------------------------- media playback

    def _connect_playback(self) -> None:
        self.playback.positionChanged.connect(self._on_position_changed)
        self.playback.playbackStateChanged.connect(self._on_playback_state_changed)
        self.playback.errorRaised.connect(self._on_playback_error)
        self.playback.player.mediaStatusChanged.connect(self._on_media_status_changed)

    @Slot(int)
    def _on_position_changed(self, milliseconds: int) -> None:
        if self._mode != "library" or self._recording is None:
            return
        seconds = max(0, milliseconds) / 1000.0
        self.current_time_label.setText(format_clock_centis(seconds))
        self.waveform.set_position(seconds)
        self._refresh_timer_dim()

    def _on_playback_state_changed(self, state: object) -> None:
        if self._mode != "library":
            return
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_button.set_mode("pause" if playing else "play", outlined=playing)
        self._refresh_timer_dim()

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if self._mode == "library" and status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.playback.stop()
            self.play_button.set_mode("play", outlined=False)
            self.waveform.set_position(0.0)
            self.current_time_label.setText(format_clock_centis(0.0))
            self._refresh_timer_dim()

    def _on_playback_error(self, message: str) -> None:
        if self._mode == "library" and self._recording is not None:
            self.status_label.setText("无法播放此录音")
            self.arc_spinner.set_loading(False)
            show_error(self, "无法播放录音", message)

    def _toggle_playback(self) -> None:
        if self._recording is None or self._busy or not Path(self._recording.file_path).is_file():
            return
        if not self.playback.is_playing() and self.playback.position_ms() >= max(0, int(self._duration * 1000) - 80):
            self.playback.seek_ms(0)
            self.waveform.set_position(0.0)
            self.current_time_label.setText(format_clock_centis(0.0))
        self.playback.toggle()

    def _play_clicked(self) -> None:
        if self._mode == "recording":
            self._toggle_recording_pause()
        elif self._mode == "library":
            self._toggle_playback()

    def _restart_playback(self) -> None:
        if self._mode != "library" or self._recording is None:
            return
        self.playback.seek_ms(0)
        self.waveform.set_position(0.0)
        self.current_time_label.setText(format_clock_centis(0.0))
        self._refresh_timer_dim()

    def _on_waveform_seek(self, seconds: float) -> None:
        if self._mode != "library" or self._recording is None:
            return
        if not Path(self._recording.file_path).is_file():
            return
        self.playback.seek_seconds(seconds)
        self.current_time_label.setText(format_clock_centis(seconds))
        self.waveform.set_position(seconds)
        self._refresh_timer_dim()

    def _show_speed_menu(self) -> None:
        if not self.speed_button.isEnabled():
            return
        menu = QMenu(self)
        for rate in SPEED_OPTIONS:
            label = "1 × (普通)" if abs(rate - 1.0) < 1e-6 else f"{rate:g} ×"
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(abs(rate - self._speed) < 1e-6)
            action.triggered.connect(lambda _checked=False, value=rate: self._set_speed(value))
        menu.adjustSize()
        origin = self.speed_button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 5))
        menu.exec(origin)

    def _set_speed(self, rate: float) -> None:
        self._speed = float(rate)
        self.playback.set_rate(self._speed)
        label = "1 ×" if abs(rate - 1.0) < 1e-6 else f"{rate:g} ×"
        self.speed_button.set_text(label)

    # ---------------------------------------------------------------- markers

    def _reload_markers(self) -> None:
        if self._recording is None:
            return
        self._markers = self.context.database.list_markers(self._recording.id)
        self.waveform.set_markers(self._markers)
        self._close_markers_flyout()

    def _marker_clicked(self) -> None:
        if self._mode == "recording":
            if self._capture.state not in {CaptureState.RECORDING, CaptureState.PAUSED}:
                return
            offset = self._capture.duration_seconds
            self._draft_markers.append((max(0.0, offset), f"标记 {len(self._draft_markers) + 1}"))
            return
        if self._recording is None or self._busy or not Path(self._recording.file_path).is_file():
            return
        position = min(self._duration, self.playback.position_ms() / 1000.0)
        note = f"标记 {len(self._markers) + 1}"
        try:
            self.context.database.add_marker(self._recording.id, position, note)
        except Exception as error:
            show_error(self, "添加标记失败", error)
            return
        self._reload_markers()

    def _close_markers_flyout(self) -> None:
        flyout = self._markers_flyout
        self._markers_flyout = None
        if flyout is None:
            return
        try:
            flyout.close()
            flyout.deleteLater()
        except RuntimeError:
            # Qt auto-closes popup flyouts on outside-click/Escape and, with
            # WA_DeleteOnClose, may remove the underlying C++ object first.
            pass

    def _forget_markers_flyout(self, flyout: QFrame) -> None:
        if self._markers_flyout is flyout:
            self._markers_flyout = None

    def _show_markers_flyout(self) -> None:
        if not self.marker_chevron_button.isEnabled():
            return
        self._close_markers_flyout()
        self._markers = self.context.database.list_markers(self._selected_id) if self._selected_id else []
        flyout = QFrame(self, Qt.WindowType.Popup)
        flyout.setObjectName("refFlyout")
        flyout.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        flyout.destroyed.connect(lambda *_args, current=flyout: self._forget_markers_flyout(current))
        layout = QVBoxLayout(flyout)
        if not self._markers:
            layout.setContentsMargins(18, 14, 18, 16)
            label = QLabel("无标记")
            label.setMinimumWidth(110)
            layout.addWidget(label)
        else:
            layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(4)
            for marker in self._markers:
                row = QWidget()
                row_layout = QHBoxLayout(row)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setSpacing(4)
                time_button = QPushButton(format_duration(marker.time_offset))
                time_button.setObjectName("refFlatButton")
                time_button.setToolTip(f"跳转到 {format_duration(marker.time_offset)}")
                time_button.clicked.connect(
                    lambda _checked=False, offset=marker.time_offset: self._seek_marker(offset, flyout)
                )
                row_layout.addWidget(time_button)
                note = ElidedLabel(marker.note or "未填写备注")
                note.setMinimumWidth(120)
                note.setMaximumWidth(180)
                note.setToolTip(marker.note)
                row_layout.addWidget(note, 1)
                edit = ThemedIconButton("edit", self.theme, "编辑标记备注", icon_size=14, parent=row)
                edit.setFixedSize(30, 30)
                edit.clicked.connect(lambda _checked=False, item=marker: self._edit_marker(item))
                row_layout.addWidget(edit)
                remove = ThemedIconButton(
                    "trash", self.theme, "删除标记", color_key="danger", icon_size=14, parent=row
                )
                remove.setFixedSize(30, 30)
                remove.clicked.connect(lambda _checked=False, item=marker: self._delete_marker(item))
                row_layout.addWidget(remove)
                layout.addWidget(row)
        flyout.adjustSize()
        anchor = self.marker_chevron_button.mapToGlobal(QPoint(self.marker_chevron_button.width(), 0))
        x = anchor.x() - flyout.width()
        y = anchor.y() - flyout.height() - 6
        flyout.move(x, y)
        flyout.show()
        self._markers_flyout = flyout

    def _seek_marker(self, offset: float, flyout: QFrame | None = None) -> None:
        if self._recording is None or self._mode != "library":
            return
        self.playback.seek_seconds(offset)
        self.waveform.set_position(offset)
        self.current_time_label.setText(format_clock_centis(offset))
        if flyout is not None:
            if self._markers_flyout is flyout:
                self._close_markers_flyout()
            else:
                with suppress(RuntimeError):
                    flyout.close()

    def _edit_marker(self, marker: Marker) -> None:
        self._close_markers_flyout()
        dialog = TextEntryDialog(
            self,
            title="编辑标记备注",
            label="标记备注",
            initial=marker.note,
            placeholder="记录这段音频的重点",
            helper=f"时间点：{format_duration(marker.time_offset)}",
            select_all=True,
        )
        if dialog.exec() != TextEntryDialog.DialogCode.Accepted:
            return
        try:
            self.context.database.update_marker(marker.id, time_offset=marker.time_offset, note=dialog.value())
        except Exception as error:
            show_error(self, "更新标记失败", error)
            return
        self._reload_markers()

    def _delete_marker(self, marker: Marker) -> None:
        self._close_markers_flyout()
        if not confirm(
            self,
            "删除标记？",
            f"将删除 {format_duration(marker.time_offset)} 的标记“{marker.note or '未填写备注'}”。",
            confirm_text="删除标记",
            destructive=True,
        ):
            return
        try:
            self.context.database.delete_marker(marker.id)
        except Exception as error:
            show_error(self, "删除标记失败", error)
            return
        self._reload_markers()

    # -------------------------------------------------------------- recording

    def _refresh_mic_button(self, *, rescan: bool = False) -> None:
        try:
            self._devices = list_input_devices(rescan=rescan)
        except Exception:
            self._devices = []
        preferred = select_input_device(self._devices, self.context.settings_service.current.default_input_device)
        name = preferred.name if preferred is not None else "未发现麦克风"
        self.mic_button.set_text(name)
        self._preferred_device = preferred

    def _poll_input_devices(self) -> None:
        if self._mode == "library":
            self._refresh_mic_button(rescan=True)

    def _on_audio_inputs_changed(self) -> None:
        if self._mode == "library":
            self._refresh_mic_button(rescan=True)

    def _show_device_menu(self) -> None:
        if self._mode == "recording" or not self.mic_button._enabled:  # noqa: SLF001 - internal enabled state
            return
        self._refresh_mic_button(rescan=True)
        menu = QMenu(self)
        if not self._devices:
            menu.addAction("未发现可用的麦克风").setEnabled(False)
        else:
            current_name = self._preferred_device.name if self._preferred_device is not None else None
            for device in self._devices:
                label = device.name + ("  ·  系统默认" if device.is_default else "")
                action = menu.addAction(label)
                action.setCheckable(True)
                action.setChecked(device.name == current_name)
                action.triggered.connect(
                    lambda _checked=False, name=device.name: self._select_microphone(name)
                )
        menu.exec(self.mic_button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    def _select_microphone(self, name: str) -> None:
        try:
            self.context.settings_service.update(default_input_device=name)
        except Exception as error:
            show_error(self, "无法保存麦克风设置", error)
            return
        self._refresh_mic_button()

    def _record_clicked(self) -> None:
        if self._mode == "recording":
            self._stop_recording()
        elif self._mode == "library":
            self._begin_recording()

    def _begin_recording(self) -> None:
        if self._mode != "library" or self._busy:
            return
        self.playback.pause()
        try:
            ensure_disk_space(self.context.paths.cache, MIN_FREE_BYTES_TO_START)
        except Exception as error:
            show_error(self, "无法开始录音", error)
            return
        self._refresh_mic_button(rescan=True)
        device = self._preferred_device
        if device is None:
            error = AudioDeviceError(
                "未发现可用的 WASAPI 麦克风。请连接麦克风并允许应用访问麦克风。",
                permission_denied=True,
            )
            show_error(self, "无法开始录音", error)
            return
        settings = self.context.settings_service.current
        try:
            self._capture.start(device.index, noise_reduction=settings.noise_reduction)
        except Exception as error:
            LOGGER.warning("recording_start_failed error=%s", type(error).__name__)
            message = getattr(error, "user_message", str(error)) or "无法开始录音。"
            if isinstance(error, AudioDeviceError):
                message += "\n请确认已在 Windows 隐私设置中允许麦克风访问，并检查设备是否被占用。"
            show_error(self, "无法开始录音", message)
            return
        self._started_at_local = datetime.now().astimezone()
        self._draft_markers = []
        self._recording_paused = False
        self._mode = "recording"
        self._enter_recording_ui()
        self._record_timer.start()
        self._disk_timer.start()

    def _enter_recording_ui(self) -> None:
        self._close_markers_flyout()
        self.playback.stop()
        self.sidebar.setVisible(False)
        self.right_header.setVisible(False)
        self.waveform.set_recording()
        self.record_button.set_mode("stop")
        self.record_button.setEnabled(True)
        self.play_button.set_mode("pause", outlined=True)
        self.play_button.setEnabled(True)
        self.play_button.setToolTip("暂停录制")
        self.play_button.setAccessibleName("暂停录制")
        self.restart_button.setVisible(False)
        self.speed_button.setVisible(False)
        self.timer_slash_label.setVisible(False)
        self.total_time_label.setVisible(False)
        self.marker_chevron_button.setVisible(False)
        self._apply_bottom_bar_mode(True)
        self.marker_button.setEnabled(True)
        self.mic_button.set_enabled(False)
        self._set_share_available(False)
        self.status_container.setVisible(False)
        self.arc_spinner.set_loading(False)
        self.current_time_label.setText(format_clock_centis(0.0))
        self._refresh_timer_dim()
        self.stack.setCurrentWidget(self.library_page)

    def _leave_recording_ui(self) -> None:
        self._mode = "library"
        self.sidebar.setVisible(True)
        self.right_header.setVisible(True)
        self.record_button.set_mode("record")
        self.record_button.setEnabled(True)
        self.play_button.set_mode("play", outlined=False)
        self.play_button.setToolTip("播放")
        self.play_button.setAccessibleName("播放")
        self.restart_button.setVisible(True)
        self.speed_button.setVisible(True)
        self.timer_slash_label.setVisible(True)
        self.total_time_label.setVisible(True)
        self.marker_chevron_button.setVisible(True)
        self._apply_bottom_bar_mode(False)
        self.mic_button.set_enabled(True)
        self._recording_paused = False
        self._refresh_mic_button(rescan=True)

    def _record_tick(self) -> None:
        if self._mode != "recording":
            return
        duration = self._capture.duration_seconds
        self.current_time_label.setText(format_clock_centis(duration))
        self.waveform.set_recording_peaks(
            self._capture.live_peaks(), duration, self._capture.peaks_per_second
        )
        error = self._capture.take_error()
        if error is not None:
            self._recording_paused = self._capture.state == CaptureState.PAUSED
            self.play_button.set_mode("play", outlined=False)
            self.play_button.setToolTip("继续录制")
            self.play_button.setAccessibleName("继续录制")
            self._refresh_timer_dim()
            show_error(self, "麦克风连接中断", error)

    def _toggle_recording_pause(self) -> None:
        if self._mode != "recording":
            return
        if self._capture.state == CaptureState.RECORDING:
            self._capture.pause()
            self._recording_paused = True
            self.play_button.set_mode("play", outlined=False)
            self.play_button.setToolTip("继续录制")
            self.play_button.setAccessibleName("继续录制")
            self._refresh_timer_dim()
        elif self._capture.state == CaptureState.PAUSED:
            try:
                self._capture.resume()
            except Exception as error:
                show_error(self, "无法继续录音", error)
                return
            self._recording_paused = False
            self.play_button.set_mode("pause", outlined=True)
            self.play_button.setToolTip("暂停录制")
            self.play_button.setAccessibleName("暂停录制")
            self._refresh_timer_dim()

    def _check_disk_space(self) -> None:
        if self._mode != "recording":
            return
        try:
            ensure_disk_space(self.context.paths.cache, 50 * 1024 * 1024)
        except DiskSpaceError as error:
            self._disk_timer.stop()
            show_error(self, "磁盘空间不足", error)
            self._stop_recording()

    def _stop_recording(self) -> None:
        if self._mode != "recording":
            return
        self._record_timer.stop()
        self._disk_timer.stop()
        try:
            result = self._capture.stop()
        except Exception as error:
            show_error(self, "停止录音失败", error)
            return
        self.record_button.setEnabled(False)
        self.play_button.setEnabled(False)
        self.marker_button.setEnabled(False)
        self.mic_button.set_enabled(False)
        if result.frames <= 0:
            remove_capture_cache(result.wav_path, result.manifest_path)
            self._leave_recording_ui()
            self.refresh_library(None)
            show_error(self, "没有录到可保存的音频", "请检查麦克风后重试。")
            return
        settings = self.context.settings_service.current
        pending = _PendingSave(
            result=result,
            started_at_local=self._started_at_local or datetime.now().astimezone(),
            markers=list(self._draft_markers),
            noise_reduction=settings.noise_reduction,
            recording_format=settings.recording_format,
            audio_quality=settings.audio_quality,
            recording_id=result.session_id,
        )
        self._save_context = pending
        self._start_save(pending)

    def _start_save(self, pending: _PendingSave) -> None:
        save_directory = self._ensure_save_directory()
        database = self.context.database
        ffmpeg = self.context.ffmpeg

        def work() -> Recording:
            return finalize_recording(
                database=database,
                ffmpeg=ffmpeg,
                wav_path=pending.result.wav_path,
                save_directory=save_directory,
                created_at_local=pending.started_at_local,
                markers=pending.markers,
                noise_reduction=pending.noise_reduction,
                recording_id=pending.recording_id,
                recording_format=pending.recording_format,
                audio_quality=pending.audio_quality,
            )

        self.tasks.submit(
            work,
            on_success=lambda recording: self._save_succeeded(pending, recording),
            on_error=lambda error: self._save_failed(pending, error),
        )

    def _save_succeeded(self, pending: _PendingSave, recording: Recording) -> None:
        if self._save_context is not pending:
            return
        self._save_context = None
        remove_capture_cache(pending.result.wav_path, pending.result.manifest_path)
        self._draft_markers = []
        self._leave_recording_ui()
        self._selected_id = None
        self.refresh_library(recording.id)

    def _save_failed(self, pending: _PendingSave, error: Exception) -> None:
        if self._save_context is not pending:
            return
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("录音机")
        box.setText("保存录音失败")
        box.setInformativeText(
            f"{describe_error(error)}\n\n录音仍安全保存在缓存中。可以重试保存，或放弃本次录音。"
        )
        retry_button = box.addButton("重试保存", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("放弃录音", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(retry_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is retry_button:
            self._start_save(pending)
        elif clicked is discard_button:
            remove_capture_cache(pending.result.wav_path, pending.result.manifest_path)
            self._save_context = None
            self._draft_markers = []
            self._leave_recording_ui()
            self.refresh_library(None)
        else:
            # Escape dismisses the dialog; keep the failed recording retryable.
            pass

    # --------------------------------------------------------------- import/new

    def _import_files(self) -> None:
        if self._mode != "library" or self._busy:
            return
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            "导入文件",
            "",
            "音频文件 (*.m4a *.wav *.mp3 *.wma *.flac)",
        )
        if not paths:
            return
        database = self.context.database
        ffmpeg = self.context.ffmpeg
        self._busy = True
        self.setCursor(Qt.CursorShape.WaitCursor)

        def work() -> list[Recording]:
            imported: list[Recording] = []
            for raw in paths:
                try:
                    imported.append(import_recording_file(raw, database, ffmpeg))
                except Exception as error:
                    LOGGER.warning("import_failed path=%s error=%s", raw, type(error).__name__)
                    raise RecorderError(f"无法导入“{Path(raw).name}”：{describe_error(error)}", code="import_failed") from error
            return imported

        self.tasks.submit(
            work,
            on_success=self._import_succeeded,
            on_error=self._import_failed,
        )

    def _import_succeeded(self, recordings: list[Recording]) -> None:
        self._busy = False
        self.unsetCursor()
        if self._mode == "library" and recordings:
            self.refresh_library(recordings[-1].id)

    def _import_failed(self, error: Exception) -> None:
        self._busy = False
        self.unsetCursor()
        show_error(self, "导入失败", error)
        if self._mode == "library":
            self.refresh_library(self._selected_id)

    # ------------------------------------------------------------ top bar menus

    def _menu_action(self, menu: QMenu, name: str, text: str, callback: object, *, enabled: bool = True) -> QAction:
        action = QAction(icon(name, self.theme.colors()["text"], 16), text, menu)
        action.triggered.connect(lambda _checked=False: callback())  # type: ignore[operator]
        action.setEnabled(enabled)
        menu.addAction(action)
        return action

    def _show_more_menu(self) -> None:
        menu = QMenu(self)
        has_selection = self._recording is not None and self._mode == "library"
        self._menu_action(menu, "edit", "重命名录音", self._rename_selected, enabled=has_selection)
        self._menu_action(menu, "folder", "在文件夹中显示", self._show_selected_in_folder, enabled=has_selection)
        self._menu_action(menu, "trash", "删除录制内容", self._delete_selected, enabled=has_selection)
        menu.addSeparator()
        self._menu_action(menu, "settings", "设置", self.show_settings)
        menu.exec(self.more_button.mapToGlobal(QPoint(self.more_button.width() - menu.sizeHint().width(), self.more_button.height() + 2)))

    def _show_item_context_menu(self, recording: Recording, global_pos: QPoint) -> None:
        self._select_recording(recording.id)
        menu = QMenu(self)
        self._menu_action(menu, "edit", "重命名录音", self._rename_selected)
        self._menu_action(menu, "folder", "在文件夹中显示", self._show_selected_in_folder)
        menu.addSeparator()
        self._menu_action(menu, "export", "导出为 M4A / WAV…", self._export_selected)
        self._menu_action(menu, "share", "分享", self._share_selected)
        self._menu_action(menu, "clock", "转录文本…", self._open_transcript_dialog)
        self._menu_action(menu, "scissors", "剪辑…", self._trim_selected)
        self._menu_action(
            menu,
            "undo",
            "撤销剪辑",
            self._undo_trim_selected,
            enabled=bool(recording.id and self.context.clip_service.can_undo(recording.id)),
        )
        menu.addSeparator()
        self._menu_action(menu, "search", "搜索、排序与批量操作…", self._open_library_tools)
        self._menu_action(menu, "settings", "高级设置…", self._open_advanced_settings)
        menu.addSeparator()
        self._menu_action(menu, "trash", "删除录制内容", self._delete_selected)
        menu.exec(global_pos)

    def _selected_path(self) -> Path | None:
        if self._recording is None:
            return None
        return Path(self._recording.file_path)

    def _share_selected(self) -> None:
        if self._recording is None:
            return
        path = Path(self._recording.file_path)
        if not path.is_file():
            show_error(self, "找不到录音文件", "录音可能已被移动或删除。")
            return
        try:
            from recorder.services.windows_integration import share_file

            share_file(path)
        except Exception as error:
            LOGGER.info("share_ui_failed error=%s", type(error).__name__)
            clipboard = QApplication.clipboard()
            if clipboard is not None:
                clipboard.setText(str(path))
            show_info(self, "已复制录音路径", "当前系统无法打开分享面板。录音文件路径已复制到剪贴板。")

    def _show_selected_in_folder(self) -> None:
        path = self._selected_path()
        if path is None or not path.exists():
            show_error(self, "找不到录音文件", "录音可能已被移动或删除。")
            return
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", str(path)], close_fds=True, creationflags=_NO_WINDOW)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path.parent)])
        except OSError as error:
            show_error(self, "无法打开文件位置", error)

    def _rename_selected(self) -> None:
        if self._recording is None or self._busy or self._mode != "library":
            return
        recording = self._recording

        def validator(text: str) -> str | None:
            try:
                name = validate_display_name(text)
                check_name_conflict(self.context.database, name, exclude_id=recording.id)
                return None
            except RecorderError as error:
                return error.user_message

        dialog = TextEntryDialog(
            self,
            title="重命名录音",
            label="录音名称",
            initial=recording.display_name,
            placeholder="输入新的录音名称",
            validator=validator,
            helper="名称不能与其他录音重复；声音文件会同步重命名。",
            select_all=True,
        )
        if dialog.exec() != TextEntryDialog.DialogCode.Accepted:
            return
        self.playback.unload()
        try:
            rename_recording(self.context.database, recording.id, dialog.value())
        except Exception as error:
            self.refresh_library(recording.id)
            show_error(self, "重命名失败", error)
            return
        self.refresh_library(recording.id)

    def _delete_selected(self) -> None:
        if self._recording is None or self._busy or self._mode != "library":
            return
        recording = self._recording
        if not confirm(
            self,
            "删除录制内容？",
            f"将从列表中移除“{recording.display_name}”，并将音频文件移入 Windows 回收站。",
            confirm_text="删除",
            cancel_text="取消",
            destructive=True,
        ):
            return
        self.playback.unload()
        try:
            trash_recording(self.context.database, recording.id)
        except Exception as error:
            self.refresh_library(recording.id)
            show_error(self, "删除失败", error)
            return
        self._selected_id = None
        self.refresh_library(None)

    def _export_selected(self) -> None:
        if self._recording is None or self._busy or self._mode != "library":
            return
        recording = self._recording
        suffix = recording.format.lower()
        default_path = str(
            Path(recording.file_path).parent / f"{make_safe_filename_stem(recording.display_name)}.{suffix}"
        )
        destination, selected_filter = QFileDialog.getSaveFileName(
            self, "导出录音", default_path, "M4A 音频 (*.m4a);;WAV 音频 (*.wav)"
        )
        if not destination:
            return
        target = Path(destination)
        if target.suffix.lower() not in {".m4a", ".wav"}:
            target = target.with_suffix(".wav" if "WAV" in selected_filter else ".m4a")
        self._busy = True
        self.setCursor(Qt.CursorShape.WaitCursor)
        ffmpeg = self.context.ffmpeg
        self.tasks.submit(
            lambda: export_recording(recording, target, ffmpeg),
            on_success=lambda _result: self._export_succeeded(target),
            on_error=self._export_failed,
        )

    def _export_succeeded(self, target: Path) -> None:
        self._busy = False
        self.unsetCursor()
        show_info(self, "导出完成", f"录音已导出到：\n{target}")

    def _export_failed(self, error: Exception) -> None:
        self._busy = False
        self.unsetCursor()
        show_error(self, "导出失败", error)

    # ----------------------------------------------------- extended feature hooks

    def _open_library_tools(self) -> None:
        if self._mode != "library" or self._busy:
            return
        from recorder.ui.reference_extras import LibraryToolsDialog

        dialog = LibraryToolsDialog(self.context, self.theme, self)
        dialog.exec()
        if self._mode == "library":
            self.refresh_library(self._selected_id)

    def _open_transcript_dialog(self) -> None:
        if self._recording is None or self._mode != "library" or self._busy:
            return
        from recorder.ui.reference_extras import TranscriptDialog

        dialog = TranscriptDialog(self.context, self.theme, self._recording, self)
        dialog.seekRequested.connect(self._seek_from_transcript)
        dialog.exec()
        if self._mode == "library" and self._selected_id is not None:
            self.refresh_library(self._selected_id)

    def _seek_from_transcript(self, seconds: float) -> None:
        if self._recording is None or self._mode != "library":
            return
        self.playback.seek_seconds(seconds)
        self.waveform.set_position(seconds)
        self.current_time_label.setText(format_clock_centis(seconds))
        if not self.playback.is_playing():
            self.playback.play()

    def _open_advanced_settings(self) -> None:
        if self._mode != "library" or self._busy:
            return
        from recorder.ui.reference_extras import AdvancedSettingsDialog

        dialog = AdvancedSettingsDialog(self.context, self.theme, self)
        dialog.exec()
        if self._mode == "library":
            self._refresh_mic_button(rescan=True)
            self.refresh_library(self._selected_id)

    def _trim_selected(self) -> None:
        if self._recording is None or self._busy or self._mode != "library":
            return
        recording = self._recording
        dialog = TrimDialog(
            self, duration=recording.duration, waveform=self._waveform_data, theme=self.theme
        )
        if dialog.exec() != TrimDialog.DialogCode.Accepted:
            return
        start, end = dialog.values()
        self.playback.unload()
        self._busy = True
        self.setCursor(Qt.CursorShape.WaitCursor)
        service = self.context.clip_service
        self.tasks.submit(
            lambda: service.trim(recording.id, start, end),
            on_success=lambda _result: self._trim_succeeded(recording.id),
            on_error=lambda error: self._trim_failed(recording.id, error),
        )

    def _trim_succeeded(self, recording_id: str) -> None:
        self._busy = False
        self.unsetCursor()
        if self._mode == "library":
            self.refresh_library(recording_id)
            show_info(self, "剪辑完成", "已保留所选区间。可在右键菜单中点击“撤销剪辑”还原。")

    def _trim_failed(self, recording_id: str, error: Exception) -> None:
        self._busy = False
        self.unsetCursor()
        if self._mode == "library":
            self.refresh_library(recording_id)
            show_error(self, "剪辑失败", error)

    def _undo_trim_selected(self) -> None:
        if self._recording is None or self._busy or self._mode != "library":
            return
        recording = self._recording
        if not self.context.clip_service.can_undo(recording.id):
            show_info(self, "没有可撤销的剪辑", "当前录音没有可撤销的剪辑备份。")
            return
        if not confirm(
            self,
            "撤销上次剪辑？",
            "将恢复剪辑前的音频、时长、标记和转录缓存。剪辑之后进行的其他编辑也会被还原。",
            confirm_text="撤销剪辑",
        ):
            return
        self.playback.unload()
        self._busy = True
        self.setCursor(Qt.CursorShape.WaitCursor)
        service = self.context.clip_service
        self.tasks.submit(
            lambda: service.undo(recording.id),
            on_success=lambda _result: self._undo_succeeded(recording.id),
            on_error=lambda error: self._trim_failed(recording.id, error),
        )

    def _undo_succeeded(self, recording_id: str) -> None:
        self._busy = False
        self.unsetCursor()
        if self._mode == "library":
            self.refresh_library(recording_id)
            show_info(self, "已撤销剪辑", "已恢复剪辑前的音频、时长、标记和转录缓存。")

    # ----------------------------------------------------------- settings/nav

    def show_settings(self) -> None:
        if self._mode != "library" or self._busy:
            return
        self._close_markers_flyout()
        self.playback.pause()
        self._mode = "settings"
        if self.settings_view is None:
            self.settings_view = ReferenceSettingsView(self.context, self.theme, self)
            self.settings_view.backRequested.connect(self.show_library)
            self.stack.addWidget(self.settings_view)
        self.settings_view.refresh_from_settings()
        self.stack.setCurrentWidget(self.settings_view)

    def show_library(self) -> None:
        if self._mode == "recording":
            return
        self.stack.setCurrentWidget(self.library_page)
        self._mode = "library"
        self.refresh_library(self._selected_id)

    def settings_changed(self) -> None:
        """Called by the settings page after a successfully persisted choice."""

        if self._mode == "library":
            self._refresh_mic_button()

    # ------------------------------------------------------------------ closing

    def _prompt_recording_close(self) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("录音机")
        box.setText("要如何处理当前录音？")
        box.setInformativeText("停止并保存会将已录制的内容编码保存；丢弃会删除本次缓存。")
        continue_button = box.addButton("继续录音", QMessageBox.ButtonRole.RejectRole)
        save_button = box.addButton("停止并保存", QMessageBox.ButtonRole.AcceptRole)
        discard_button = box.addButton("丢弃录音", QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(save_button)
        box.setEscapeButton(continue_button)
        box.exec()
        clicked = box.clickedButton()
        if clicked is save_button:
            return "save"
        if clicked is discard_button:
            return "discard"
        return "continue"

    def closeEvent(self, event: QEvent) -> None:  # noqa: N802
        if self._mode == "recording":
            if self._save_context is not None or self._capture.state == CaptureState.IDLE:
                # Saving or finalizing: do not tear down a worker that is writing the recording.
                event.ignore()
                return
            choice = self._prompt_recording_close()
            if choice == "save":
                self._stop_recording()
                event.ignore()
                return
            if choice == "discard":
                self._record_timer.stop()
                self._disk_timer.stop()
                self._capture.discard()
                self._leave_recording_ui()
            else:
                event.ignore()
                return
        if self._selected_id is not None:
            self.playback.unload()
        self.tasks.shutdown(30000)
        self.context.database.close()
        event.accept()


# Local alias only to keep type checkers from resolving an Any import.
