"""Application data locations and the Windows known-folder default save path."""

from __future__ import annotations

import ctypes
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from platformdirs import user_data_dir


def _windows_documents_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class _Guid(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", ctypes.c_ubyte * 8),
            ]

        guid = _Guid()
        guid.Data1 = 0xFDD39AD0
        guid.Data2 = 0x238F
        guid.Data3 = 0x46AF
        guid.Data4 = (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7)
        shell32: Any = ctypes.windll.shell32
        ole32: Any = ctypes.windll.ole32
        pointer = ctypes.c_wchar_p()
        result = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(pointer))
        if result != 0 or not pointer.value:
            return None
        try:
            return Path(pointer.value)
        finally:
            ole32.CoTaskMemFree(pointer)
    except (AttributeError, OSError):
        return None


def default_recordings_dir() -> Path:
    """Return the Windows Documents ``Recordings`` folder, with a portable fallback."""

    documents = _windows_documents_dir() or Path.home() / "Documents"
    return documents / "Recordings"


def _is_writable_directory(directory: Path) -> bool:
    """Probe whether data can actually be stored in a candidate app-data directory."""

    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".recorder-write-probe-{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class AppPaths:
    """Resolved directories for database, settings, caches, logs, backups and local models."""

    root: Path

    @classmethod
    def from_root(cls, root: str | Path) -> AppPaths:
        """Create all application paths below an explicit root directory."""

        return cls(root=Path(root))

    @classmethod
    def default(cls) -> AppPaths:
        """Resolve a writable per-user data directory.

        Prefer ``%LOCALAPPDATA%\\Recorder``. Some locked-down Windows sessions deny
        access to the profile's AppData tree; in that case keep the application usable
        with a directory beside the executable/project, then the temp directory.
        """

        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            root = Path(local_app_data) / "Recorder"
        else:
            root = Path(user_data_dir("Recorder", "Recorder"))
        candidates = [root]
        roaming_app_data = os.environ.get("APPDATA")
        if roaming_app_data:
            candidates.append(Path(roaming_app_data) / "Recorder")
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / "RecorderData")
        else:
            candidates.append(Path.cwd() / "RecorderData")
        candidates.append(Path(tempfile.gettempdir()) / "Recorder")
        for candidate in candidates:
            if _is_writable_directory(candidate):
                return cls(root=candidate)
        return cls(root=root)

    @property
    def database(self) -> Path:
        return self.root / "recorder.db"

    @property
    def settings(self) -> Path:
        return self.root / "settings.json"

    @property
    def cache(self) -> Path:
        return self.root / "Cache"

    @property
    def logs(self) -> Path:
        return self.root / "Logs"

    @property
    def backups(self) -> Path:
        return self.root / "Backups"

    @property
    def models(self) -> Path:
        return self.root / "Models"

    def ensure(self) -> None:
        """Create the application-owned directories; the recordings folder is created by settings."""

        for directory in (self.root, self.cache, self.logs, self.backups, self.models):
            directory.mkdir(parents=True, exist_ok=True)
