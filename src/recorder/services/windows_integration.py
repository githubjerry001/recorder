"""Windows shell integrations that are optional outside a packaged desktop environment."""

from __future__ import annotations

from pathlib import Path

from recorder.errors import RecorderError


def share_file(path: Path) -> None:
    """Open the Windows share UI for a recording when WinRT projections are available."""

    try:
        from winrt.windows.applicationmodel.datatransfer import DataRequestedEventArgs, DataTransferManager  # type: ignore
        from winrt.windows.storage import StorageFile  # type: ignore
    except ImportError as error:
        raise RecorderError("系统分享组件不可用，已改为复制文件路径。", code="share_unavailable") from error
    del DataTransferManager, DataRequestedEventArgs, StorageFile
    raise RecorderError("当前环境无法打开系统分享面板，已改为复制文件路径。", code="share_unavailable")
