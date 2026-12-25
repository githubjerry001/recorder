"""WinUI-inspired palette, application stylesheet and system dark-mode following."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "window": "#202020",
        "popup": "#2B2B2B",
        "card": "rgba(255, 255, 255, 14)",
        "card_strong": "rgba(255, 255, 255, 22)",
        "surface": "rgba(255, 255, 255, 16)",
        "surface_hover": "rgba(255, 255, 255, 28)",
        "surface_pressed": "rgba(255, 255, 255, 12)",
        "surface_disabled": "rgba(255, 255, 255, 7)",
        "input": "rgba(255, 255, 255, 18)",
        "input_hover": "rgba(255, 255, 255, 26)",
        "border": "rgba(255, 255, 255, 38)",
        "subtle_border": "rgba(255, 255, 255, 22)",
        "text": "#FFFFFF",
        "text_secondary": "#C9C9C9",
        "text_tertiary": "#9C9C9C",
        "text_disabled": "#737373",
        "accent": "#E05252",
        "accent_hover": "#EE6B6B",
        "accent_pressed": "#C43E3E",
        "on_accent": "#FFFFFF",
        "danger": "#FF99A4",
        "danger_bg": "rgba(255, 99, 113, 38)",
        "success": "#6CCB5F",
        "success_bg": "rgba(108, 203, 95, 32)",
        "warning": "#F7C864",
        "warning_bg": "rgba(247, 200, 100, 28)",
        "wave_muted": "rgba(255, 255, 255, 92)",
        "scrollbar": "rgba(255, 255, 255, 52)",
        "scrollbar_hover": "rgba(255, 255, 255, 92)",
        "ref_sidebar": "rgba(255, 255, 255, 6)",
        "ref_bar": "rgba(32, 32, 32, 180)",
        "ref_wave": "rgba(255, 255, 255, 52)",
        "ref_record": "#E05252",
        "ref_right": "rgba(32, 32, 32, 76)",
    },
    "light": {
        "window": "#F3F3F3",
        "popup": "#F9F9F9",
        "card": "rgba(255, 255, 255, 184)",
        "card_strong": "rgba(255, 255, 255, 225)",
        "surface": "rgba(255, 255, 255, 150)",
        "surface_hover": "rgba(0, 0, 0, 12)",
        "surface_pressed": "rgba(0, 0, 0, 8)",
        "surface_disabled": "rgba(0, 0, 0, 5)",
        "input": "rgba(255, 255, 255, 205)",
        "input_hover": "rgba(255, 255, 255, 238)",
        "border": "rgba(0, 0, 0, 36)",
        "subtle_border": "rgba(0, 0, 0, 22)",
        "text": "#1B1B1B",
        "text_secondary": "#5A5A5A",
        "text_tertiary": "#777777",
        "text_disabled": "#A0A0A0",
        "accent": "#C43E3E",
        "accent_hover": "#D25A5A",
        "accent_pressed": "#A83232",
        "on_accent": "#FFFFFF",
        "danger": "#C42B1C",
        "danger_bg": "rgba(196, 43, 28, 24)",
        "success": "#0F7B0F",
        "success_bg": "rgba(15, 123, 15, 24)",
        "warning": "#9D5D00",
        "warning_bg": "rgba(157, 93, 0, 24)",
        "wave_muted": "rgba(0, 0, 0, 72)",
        "scrollbar": "rgba(0, 0, 0, 58)",
        "scrollbar_hover": "rgba(0, 0, 0, 100)",
        "ref_sidebar": "rgba(230, 241, 251, 78)",
        "ref_bar": "rgba(242, 247, 252, 165)",
        "ref_wave": "rgba(0, 0, 0, 34)",
        "ref_record": "#C43E3E",
        "ref_right": "rgba(250, 251, 252, 108)",
    },
}


def build_stylesheet(dark: bool) -> str:
    """Return the complete QSS for the active theme."""

    c = PALETTES["dark" if dark else "light"]
    return f"""
QWidget {{
    color: {c['text']};
    font-size: 14px;
}}
QMainWindow#mainWindow {{ background: transparent; }}
QWidget#root {{ background: transparent; }}
QStackedWidget {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QLabel {{ background: transparent; }}
QLabel#pageTitle {{ font-size: 30px; font-weight: 600; }}
QLabel#sectionTitle {{ font-size: 18px; font-weight: 600; }}
QLabel#subsectionTitle {{ font-size: 15px; font-weight: 600; }}
QLabel#secondaryText {{ color: {c['text_secondary']}; }}
QLabel#tertiaryText {{ color: {c['text_tertiary']}; font-size: 12px; }}
QLabel#errorLabel {{ color: {c['danger']}; font-size: 12px; }}
QLabel#warningLabel {{ color: {c['warning']}; font-size: 12px; }}
QLabel#timerLabel {{ font-size: 46px; font-weight: 300; letter-spacing: 1px; }}
QLabel#statusLabel {{ color: {c['text_secondary']}; font-size: 13px; }}
QLabel#savedHint {{ color: {c['success']}; font-size: 12px; }}
QLabel#badgeSuccess {{
    color: {c['success']}; background-color: {c['success_bg']};
    border-radius: 9px; padding: 2px 8px; font-size: 12px;
}}
QLabel#badgeFailed {{
    color: {c['danger']}; background-color: {c['danger_bg']};
    border-radius: 9px; padding: 2px 8px; font-size: 12px;
}}
QLabel#badgeWarning {{
    color: {c['warning']}; background-color: {c['warning_bg']};
    border-radius: 9px; padding: 2px 8px; font-size: 12px;
}}
QLabel#badgeNeutral {{
    color: {c['text_secondary']}; background-color: {c['surface']};
    border-radius: 9px; padding: 2px 8px; font-size: 12px;
}}
QLabel#emptyStateTitle {{ font-size: 22px; font-weight: 600; }}
QLabel#pathLabel {{
    color: {c['text_secondary']}; background-color: {c['surface']};
    border: 1px solid {c['subtle_border']}; border-radius: 6px; padding: 8px 10px;
}}
QFrame#card {{
    background-color: {c['card']};
    border: 1px solid {c['subtle_border']};
    border-radius: 8px;
}}
QFrame#cardStrong {{
    background-color: {c['card_strong']};
    border: 1px solid {c['border']};
    border-radius: 8px;
}}
QFrame#listItem {{
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
}}
QFrame#listItem:hover {{
    background-color: {c['surface_hover']};
    border-color: {c['subtle_border']};
}}
QFrame#listItem[transcriptActive="true"] {{
    background-color: {c['card_strong']};
    border-color: {c['accent']};
}}
QFrame#listItem[transcriptActive="true"] QLabel#badgeNeutral {{
    color: {c['on_accent']};
    background-color: {c['accent']};
}}
QFrame#settingsRow {{ background: transparent; border: none; }}
QFrame#divider {{ background-color: {c['subtle_border']}; max-height: 1px; min-height: 1px; border: none; }}
QPushButton {{
    color: {c['text']};
    background-color: {c['surface']};
    border: 1px solid {c['subtle_border']};
    border-bottom-color: {c['border']};
    border-radius: 6px;
    padding: 6px 13px;
    min-height: 22px;
}}
QPushButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton:pressed {{ background-color: {c['surface_pressed']}; color: {c['text_secondary']}; }}
QPushButton:disabled {{ color: {c['text_disabled']}; background-color: {c['surface_disabled']}; border-color: {c['subtle_border']}; }}
QPushButton#primaryButton {{
    color: {c['on_accent']}; background-color: {c['accent']}; border: 1px solid transparent; font-weight: 600;
}}
QPushButton#primaryButton:hover {{ background-color: {c['accent_hover']}; }}
QPushButton#primaryButton:pressed {{ background-color: {c['accent_pressed']}; }}
QPushButton#primaryButton:disabled {{ color: {c['text_tertiary']}; background-color: {c['surface_disabled']}; }}
QPushButton#dangerButton {{ color: {c['danger']}; }}
QPushButton#dangerButton:hover {{ background-color: {c['danger_bg']}; }}
QPushButton#subtleButton {{ background: transparent; border-color: transparent; }}
QPushButton#subtleButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#linkButton {{ background: transparent; border: none; color: {c['accent']}; padding: 4px 6px; }}
QPushButton#linkButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#iconButton {{ background: transparent; border: none; padding: 6px; border-radius: 6px; min-height: 0; }}
QPushButton#iconButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#iconButton:pressed {{ background-color: {c['surface_pressed']}; }}
QPushButton#iconButton:disabled {{ background: transparent; }}
QPushButton#playButton {{ background-color: {c['accent']}; border: none; border-radius: 26px; padding: 0; min-width: 52px; max-width: 52px; min-height: 52px; max-height: 52px; }}
QPushButton#playButton:hover {{ background-color: {c['accent_hover']}; }}
QPushButton#playButton:pressed {{ background-color: {c['accent_pressed']}; }}
QPushButton#markerChip {{ background-color: {c['surface']}; border-radius: 11px; padding: 4px 10px; min-height: 18px; }}
QPushButton#markerChip:hover {{ background-color: {c['surface_hover']}; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    color: {c['text']};
    background-color: {c['input']};
    border: 1px solid {c['subtle_border']};
    border-bottom-color: {c['border']};
    border-radius: 6px;
    padding: 6px 10px;
    min-height: 22px;
    selection-background-color: {c['accent']};
    selection-color: {c['on_accent']};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ background-color: {c['input_hover']}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {c['accent']}; border-bottom-width: 2px; padding-bottom: 5px; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {c['text_disabled']}; background-color: {c['surface_disabled']}; }}
QLineEdit[invalid="true"] {{ border-color: {c['danger']}; }}
QComboBox {{ padding-right: 28px; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{
    color: {c['text']}; background-color: {c['popup']};
    border: 1px solid {c['border']}; border-radius: 6px; outline: 0;
    selection-background-color: {c['surface_hover']}; selection-color: {c['text']};
    padding: 4px;
}}
QComboBox QAbstractItemView::item {{ padding: 7px 10px; border-radius: 4px; }}
QCheckBox {{ spacing: 8px; }}
QSlider::groove:horizontal {{ height: 4px; background-color: {c['surface_hover']}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background-color: {c['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0; border-radius: 8px;
    background-color: {c['accent']}; border: 1px solid {c['accent']};
}}
QSlider::handle:horizontal:hover {{ background-color: {c['accent_hover']}; }}
QProgressBar#levelBar {{
    background-color: {c['surface_hover']}; border: none; border-radius: 3px;
    max-height: 6px; min-height: 6px; text-align: center; color: transparent;
}}
QProgressBar#levelBar::chunk {{ background-color: {c['accent']}; border-radius: 3px; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {c['scrollbar']}; border-radius: 4px; min-height: 32px; margin: 0 3px; }}
QScrollBar::handle:vertical:hover {{ background: {c['scrollbar_hover']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {c['scrollbar']}; border-radius: 4px; min-width: 32px; margin: 3px 0; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QMenu {{
    background-color: {c['popup']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 5px;
}}
QMenu::item {{ padding: 7px 26px 7px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background-color: {c['surface_hover']}; }}
QMenu::item:disabled {{ color: {c['text_disabled']}; }}
QMenu::separator {{ height: 1px; background: {c['subtle_border']}; margin: 5px 8px; }}
QToolTip {{ color: {c['text']}; background-color: {c['popup']}; border: 1px solid {c['border']}; padding: 4px 7px; }}
QDialog {{ background-color: {c['popup']}; }}
QMessageBox {{ background-color: {c['popup']}; }}
QMessageBox QLabel {{ color: {c['text']}; min-width: 280px; }}
QDialogButtonBox QPushButton {{ min-width: 72px; }}
QFrame#dialogSeparator {{ background-color: {c['subtle_border']}; max-height: 1px; min-height: 1px; }}
QFrame#refSidebar {{ background-color: {c['ref_sidebar']}; border: none; }}
QFrame#rightPanel {{ background-color: {c['ref_right']}; border: none; }}
QFrame#refBottomBar {{ background-color: {c['ref_bar']}; border: none; border-top: 1px solid {c['subtle_border']}; }}
QPushButton#importButton {{
    background-color: {c['card_strong']}; border: 1px solid {c['subtle_border']};
    border-radius: 6px; padding: 6px 8px; text-align: left; font-size: 15px;
    min-height: 30px; max-height: 30px;
}}
QPushButton#importButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#importButton:focus {{ border: 1px solid {c['text']}; }}
QFrame#refListItem {{ background-color: transparent; border: 1px solid transparent; border-radius: 8px; }}
QFrame#refListItem:hover {{ background-color: {c['surface_hover']}; }}
QFrame#refListItem[selected="true"] {{
    background-color: {c['card_strong']}; border: 1px solid {c['subtle_border']};
}}
QLabel#refListTitle {{ font-size: 17px; font-weight: 600; }}
QLabel#refListMeta {{ color: {c['text_secondary']}; font-size: 14px; }}
QLabel#refRecordingTitle {{ font-size: 24px; font-weight: 600; }}
QLabel#refStatus {{ color: {c['text_secondary']}; font-size: 13px; }}
QPushButton#refFlatButton {{
    background: transparent; border: none; border-radius: 5px; padding: 5px 7px;
    color: {c['text']}; font-size: 17px;
}}
QPushButton#refFlatButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#refFlatButton:pressed {{ background-color: {c['surface_pressed']}; }}
QPushButton#refFlatButton:disabled {{ color: {c['text_disabled']}; }}
QPushButton#refFlatButton[markerAction="true"] {{ font-size: 23px; }}
QPushButton#refMoreButton {{
    background: transparent; border: none; border-radius: 5px; padding: 0;
}}
QPushButton#refMoreButton:hover {{ background-color: {c['surface_hover']}; }}
QPushButton#referenceLink {{
    color: {c['danger']}; background: transparent; border: none;
    padding: 3px 0; text-align: left; font-size: 19px;
}}
QPushButton#referenceLink:hover {{ text-decoration: underline; }}
QFrame#refFlyout {{
    background-color: {c['popup']}; border: 1px solid {c['border']}; border-radius: 8px;
}}
QLabel#refEmptyLibrary {{
    color: {c['text']}; font-size: 18px; line-height: 125%;
}}
QLabel#refDeviceName {{ color: {c['text']}; font-size: 16px; }}
QLabel#refDeviceName[disabled="true"] {{ color: {c['text_disabled']}; }}
QLabel#refTimerCurrent {{ color: {c['text']}; font-size: 28px; }}
QLabel#refTimerCurrent[recording="true"] {{ font-size: 32px; }}
QLabel#refTimerCurrent[dim="true"] {{ color: {c['text_disabled']}; }}
QLabel#refTimerSlash {{ color: {c['text_secondary']}; font-size: 28px; }}
QLabel#refTimerTotal {{ color: {c['text_secondary']}; font-size: 28px; }}
QLabel#refTimerTotal[dim="true"], QLabel#refTimerSlash[dim="true"] {{ color: {c['text_disabled']}; }}
QLabel#refAboutTitle {{ font-size: 21px; font-weight: 600; }}
QLabel#refAboutBody {{ font-size: 16px; }}
QLabel#refSettingsTitle {{ font-size: 25px; font-weight: 600; }}
QLabel#refSectionLabel {{ font-size: 17px; font-weight: 600; }}
QLabel#refChoiceLabel {{ font-size: 16px; }}
QFrame#refChoiceSeparator {{ background-color: {c['subtle_border']}; max-height: 1px; min-height: 1px; border: none; }}
"""


def build_palette(dark: bool) -> QPalette:
    """Create a QPalette so native Fusion-drawn indicators and dialogs match the theme."""

    c = PALETTES["dark" if dark else "light"]
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(c["window"]))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Base, QColor(c["window"] if dark else "#FFFFFF"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c["popup"]))
    palette.setColor(QPalette.ColorRole.Text, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Button, QColor(c["surface"]))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(c["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c["on_accent"]))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(c["text_tertiary"]))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(c["popup"]))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(c["text"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(c["text_disabled"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(c["text_disabled"]))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(c["text_disabled"]))
    return palette


class ThemeManager(QObject):
    """Apply system/light/dark modes and notify custom-painted widgets when colors change."""

    changed = Signal(bool)

    def __init__(self, application: QApplication) -> None:
        super().__init__(application)
        self._app = application
        self._mode = "system"
        self._dark = self._detect_system_dark()
        self._updating = False
        hints = self._app.styleHints()
        if hasattr(hints, "colorSchemeChanged"):
            hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)

    @property
    def dark(self) -> bool:
        """Whether the resolved active theme is dark."""

        return self._dark

    @property
    def mode(self) -> str:
        """Configured mode: ``system``, ``light`` or ``dark``."""

        return self._mode

    def colors(self) -> dict[str, str]:
        """Return the active palette mapping for custom painting."""

        return PALETTES["dark" if self._dark else "light"]

    def _detect_system_dark(self) -> bool:
        hints = self._app.styleHints()
        if hasattr(hints, "colorScheme"):
            scheme = hints.colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return True
            if scheme == Qt.ColorScheme.Light:
                return False
        return self._app.palette().window().color().lightness() < 128

    def apply_mode(self, mode: str, *, force: bool = False) -> None:
        """Switch mode, update the Fusion palette/stylesheet and emit ``changed`` when needed."""

        self._mode = mode if mode in {"system", "light", "dark"} else "system"
        hints = self._app.styleHints()
        if hasattr(hints, "setColorScheme") and hasattr(Qt, "ColorScheme"):
            scheme = Qt.ColorScheme.Unknown
            if self._mode == "dark":
                scheme = Qt.ColorScheme.Dark
            elif self._mode == "light":
                scheme = Qt.ColorScheme.Light
            self._updating = True
            try:
                hints.setColorScheme(scheme)
            finally:
                self._updating = False
        dark = self._detect_system_dark() if self._mode == "system" else self._mode == "dark"
        changed = dark != self._dark
        self._dark = dark
        self._app.setPalette(build_palette(dark))
        self._app.setStyleSheet(build_stylesheet(dark))
        if changed or force:
            self.changed.emit(dark)

    def _on_system_color_scheme_changed(self, _scheme: Any = None) -> None:
        if self._updating or self._mode != "system":
            return
        dark = self._detect_system_dark()
        if dark == self._dark:
            return
        self._dark = dark
        self._app.setPalette(build_palette(dark))
        self._app.setStyleSheet(build_stylesheet(dark))
        self.changed.emit(dark)
