"""Win32 DWM backdrop integration with explicit failure reporting for color fallback."""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

LOGGER = logging.getLogger(__name__)

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWA_MICA_EFFECT = 1029
DWMSBT_MAINWINDOW = 2
DWMWCP_ROUND = 2


class _Margins(ctypes.Structure):
    _fields_ = [
        ("cxLeftWidth", ctypes.c_int),
        ("cxRightWidth", ctypes.c_int),
        ("cyTopHeight", ctypes.c_int),
        ("cyBottomHeight", ctypes.c_int),
    ]


def _dwm_set_attribute(hwnd: int, attribute: int, value: ctypes._SimpleCData) -> bool:
    result = ctypes.windll.dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd), wintypes.DWORD(attribute), ctypes.byref(value), ctypes.sizeof(value)
    )
    return int(result) == 0


def set_window_dark(hwnd: int, dark: bool) -> bool:
    """Tell DWM to render the native frame and Mica backdrop in dark or light mode."""

    if sys.platform != "win32":
        return False
    try:
        value = ctypes.c_int(1 if dark else 0)
        return _dwm_set_attribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, value)
    except (AttributeError, OSError):
        LOGGER.warning("dwm_dark_mode_unavailable hwnd=%s", hwnd)
        return False


def enable_mica(hwnd: int, *, dark: bool) -> bool:
    """Enable Windows 11 Mica and rounded corners; return ``False`` when DWM rejects them."""

    if sys.platform != "win32":
        return False
    try:
        set_window_dark(hwnd, dark)
        corner = ctypes.c_int(DWMWCP_ROUND)
        _dwm_set_attribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, corner)
        backdrop = ctypes.c_int(DWMSBT_MAINWINDOW)
        success = _dwm_set_attribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, backdrop)
        if not success:
            # Windows 11 22H2 before the system backdrop enum was documented.
            inherited = ctypes.c_int(1)
            success = _dwm_set_attribute(hwnd, DWMWA_MICA_EFFECT, inherited)
        margins = _Margins(-1, -1, -1, -1)
        result = ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(
            wintypes.HWND(hwnd), ctypes.byref(margins)
        )
        success = success and int(result) == 0
        if not success:
            LOGGER.info("mica_unavailable hwnd=%s fallback=solid", hwnd)
        return success
    except (AttributeError, OSError):
        LOGGER.warning("dwm_mica_unavailable hwnd=%s", hwnd)
        return False
