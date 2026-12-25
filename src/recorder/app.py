"""Application entry point: service construction, theme setup, global error handling and event loop."""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import traceback
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication, QMessageBox

from recorder import APP_NAME, __version__
from recorder.audio.ffmpeg import FFmpeg
from recorder.context import RecorderContext
from recorder.data.database import Database
from recorder.logging_setup import configure_logging
from recorder.paths import AppPaths
from recorder.services.editing import ClipService
from recorder.services.settings import SettingsService
from recorder.services.transcribe import TranscriptionService
from recorder.ui.dialogs import describe_error, show_error
from recorder.ui.icons import make_app_icon
from recorder.ui.recorder_window import RecorderWindow
from recorder.ui.theme import ThemeManager

LOGGER = logging.getLogger(__name__)


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    with suppress(AttributeError, OSError):
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Recorder.Recorder.1")


def _choose_font(application: QApplication) -> None:
    available = set(QFontDatabase.families())
    families = [
        family
        for family in ("Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei")
        if family in available
    ]
    if not families:
        return
    font = QFont()
    font.setFamilies(families)
    font.setPointSize(10)
    application.setFont(font)


def _install_exception_hook(application: QApplication) -> None:
    def hook(exc_type: type[BaseException], exc_value: BaseException, exc_tb: object) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)  # type: ignore[arg-type]
            return
        LOGGER.error(
            "unhandled_exception\n%s",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),  # type: ignore[arg-type]
        )
        if os.environ.get("RECORDER_SUPPRESS_ERROR_DIALOGS") == "1":
            return
        try:
            parent = application.activeWindow()
            show_error(parent, "Recorder 遇到未预期错误", describe_error(exc_value))  # type: ignore[arg-type]
        except Exception:
            LOGGER.exception("exception_dialog_failed")

    sys.excepthook = hook


def _build_paths() -> AppPaths:
    override = os.environ.get("RECORDER_DATA_DIR")
    if override:
        return AppPaths.from_root(Path(override))
    return AppPaths.default()


def main(argv: list[str] | None = None) -> int:
    """Create all application services, show the main window and run the Qt event loop."""

    _set_windows_app_id()
    # Our layout tokens were authored against a 1280x840 surface. The installed Windows
    # Recorder opens at 1024x672 effective pixels (2048x1343 at 200% scaling), so map the
    # 1280x840 design to that physical window size instead of letting Qt use 2x for it.
    os.environ.setdefault("QT_SCALE_FACTOR", "0.8")
    application = QApplication(list(sys.argv if argv is None else argv))
    application.setApplicationName(APP_NAME)
    application.setOrganizationName("Recorder")
    application.setApplicationVersion(__version__)
    application.setStyle("Fusion")
    application.setWindowIcon(make_app_icon())
    _choose_font(application)
    paths = _build_paths()
    try:
        paths.ensure()
        configure_logging(paths.logs)
        database = Database(paths.database)
        settings_service = SettingsService(paths.settings)
        ffmpeg = FFmpeg()
        transcription = TranscriptionService(database, ffmpeg, paths.cache, paths.models)
        clip_service = ClipService(database, ffmpeg, paths.backups)
        context = RecorderContext(
            paths=paths,
            database=database,
            settings_service=settings_service,
            ffmpeg=ffmpeg,
            transcription=transcription,
            clip_service=clip_service,
        )
        theme = ThemeManager(application)
        theme.apply_mode(settings_service.current.theme, force=True)
    except Exception as error:
        LOGGER.exception("application_startup_failed")
        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle("Recorder 无法启动")
        box.setText("初始化录音机时发生错误。")
        box.setInformativeText(f"{describe_error(error)}\n\n详细诊断已写入日志：{paths.logs}")
        box.exec()
        return 1
    _install_exception_hook(application)
    window = RecorderWindow(context, theme)
    window.show()
    LOGGER.info(
        "application_started version=%s ffmpeg=%s platform=%s qt=%s",
        __version__,
        context.ffmpeg.version(),
        sys.platform,
        Qt.qVersion() if hasattr(Qt, "qVersion") else "unknown",
    )
    return int(application.exec())


if __name__ == "__main__":
    raise SystemExit(main())
