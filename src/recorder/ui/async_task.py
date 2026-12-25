"""Small Qt thread-pool bridge delivering worker results and exceptions on the UI thread."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal, Slot

LOGGER = logging.getLogger(__name__)


class _TaskSignals(QObject):
    succeeded = Signal(object)
    failed = Signal(object)


class _Task(QRunnable):
    def __init__(self, function: Callable[[], Any], signals: _TaskSignals) -> None:
        super().__init__()
        self._function = function
        self._signals = signals
        self.setAutoDelete(True)

    @Slot()
    def run(self) -> None:
        try:
            result = self._function()
        except Exception as error:
            LOGGER.exception("background_task_failed error_type=%s", type(error).__name__)
            self._signals.failed.emit(error)
        else:
            self._signals.succeeded.emit(result)


class TaskRunner(QObject):
    """Run blocking audio and transcription work outside the GUI thread with typed callbacks."""

    def __init__(self, parent: QObject | None = None, max_threads: int = 3) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_threads))
        self._signals: list[_TaskSignals] = []

    def submit(
        self,
        function: Callable[[], Any],
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None],
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        """Queue ``function``; callbacks are delivered through queued Qt signals on the UI thread."""

        signals = _TaskSignals(self)
        self._signals.append(signals)
        signals.succeeded.connect(on_success, Qt.ConnectionType.QueuedConnection)
        signals.failed.connect(on_error, Qt.ConnectionType.QueuedConnection)
        if on_finished is not None:
            signals.succeeded.connect(lambda _result: on_finished(), Qt.ConnectionType.QueuedConnection)
            signals.failed.connect(lambda _error: on_finished(), Qt.ConnectionType.QueuedConnection)
        self._pool.start(_Task(function, signals))

    def shutdown(self, timeout_ms: int = 5000) -> None:
        """Ask the pool to stop after current work and wait up to ``timeout_ms`` for workers."""

        self._pool.clear()
        if not self._pool.waitForDone(timeout_ms):
            LOGGER.warning("background_tasks_still_running timeout_ms=%s", timeout_ms)
