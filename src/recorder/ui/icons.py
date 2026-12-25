"""Small vector icon set rendered with QtSvg so no external image assets are required."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_BODIES: dict[str, str] = {
    "mic": '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 17v4"/><path d="M8 21h8"/>',
    "settings": '<path d="M4 7h10"/><circle cx="17" cy="7" r="3"/><path d="M20 17H10"/><circle cx="7" cy="17" r="3"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="m16.5 16.5 4.5 4.5"/>',
    "record": '<circle cx="12" cy="12" r="6.5" fill="{c}" stroke="none"/>',
    "pause": '<rect x="7" y="5" width="3.2" height="14" rx="1" fill="{c}" stroke="none"/><rect x="13.8" y="5" width="3.2" height="14" rx="1" fill="{c}" stroke="none"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="{c}" stroke="none"/>',
    "play": '<path d="M8 5.2v13.6a.8.8 0 0 0 1.2.7l11-6.8a.8.8 0 0 0 0-1.4l-11-6.8A.8.8 0 0 0 8 5.2z" fill="{c}" stroke="none"/>',
    "back": '<path d="m15 18-6-6 6-6"/>',
    "forward": '<path d="m9 18 6-6-6-6"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "trash": '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="m6 7 1 13h10l1-13"/><path d="M10 11v5M14 11v5"/>',
    "edit": '<path d="m4 20 4.5-1 11-11a2.1 2.1 0 0 0-3-3l-11 11L4 20z"/><path d="m14.5 6.5 3 3"/>',
    "export": '<path d="M12 16V4"/><path d="m7 9 5-5 5 5"/><path d="M5 14v5a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-5"/>',
    "folder": '<path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7z"/>',
    "more": '<circle cx="5" cy="12" r="1.7" fill="{c}" stroke="none"/><circle cx="12" cy="12" r="1.7" fill="{c}" stroke="none"/><circle cx="19" cy="12" r="1.7" fill="{c}" stroke="none"/>',
    "check": '<path d="m5 12 4 4 10-10"/>',
    "skip_back": '<path d="M6 5v14"/><path d="M19 5 9 12l10 7V5z" fill="{c}" stroke="none"/>',
    "skip_forward": '<path d="M18 5v14"/><path d="m5 5 10 7-10 7V5z" fill="{c}" stroke="none"/>',
    "marker": '<path d="M6 21V4"/><path d="M6 5h12l-3 4 3 4H6"/>',
    "volume": '<path d="M4 9v6h4l5 4V5L8 9H4z" fill="{c}" stroke="none"/><path d="M16 8a5.5 5.5 0 0 1 0 8"/><path d="M19 5a10 10 0 0 1 0 14"/>',
    "copy": '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    "undo": '<path d="M9 7 4 12l5 5"/><path d="M4 12h10a6 6 0 0 1 6 6v1"/>',
    "scissors": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M8.2 8.2 20 20M8.2 15.8 20 4"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6"/><circle cx="12" cy="7.5" r="1" fill="{c}" stroke="none"/>',
    "select": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="m8 12 2.5 2.5L16 9"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "speaker": '<path d="M4 9v6h4l5 4V5L8 9H4z" fill="{c}" stroke="none"/>',
    "chevron_down": '<path d="m6 9 6 6 6-6"/>',
    "chevron_up": '<path d="m6 15 6-6 6 6"/>',
    "palette": '<path d="M12 3a9 9 0 1 0 0 18h1.4a2 2 0 0 0 0-4H12a2 2 0 0 1 0-4h4.5A4.5 4.5 0 0 0 21 8.5C21 5.4 16.9 3 12 3z"/><circle cx="7.5" cy="10.5" r="1" fill="{c}" stroke="none"/><circle cx="10.5" cy="6.5" r="1" fill="{c}" stroke="none"/><circle cx="15" cy="7" r="1" fill="{c}" stroke="none"/>',
    "pin": '<path d="M12 21s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="9" r="2.5"/>',
    "share": '<path d="M14 4h6v6"/><path d="m20 4-9 9"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="1.4"/>',
    "restore": '<rect x="4" y="8" width="12" height="12" rx="1.2"/><path d="M8 8V4h12v12h-4"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
}


@lru_cache(maxsize=256)
def icon_pixmap(name: str, color: str, size: int = 20, scale: int = 2) -> QPixmap:
    """Render and cache a crisp high-DPI QPixmap for one named icon."""

    body = _BODIES.get(name, _BODIES["info"]).format(c=color)
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
        f'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        f"{body}</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
    painter.end()
    pixmap.setDevicePixelRatio(float(scale))
    return pixmap


@lru_cache(maxsize=128)
def icon(name: str, color: str, size: int = 20) -> QIcon:
    """Return a themed QIcon backed by a rendered SVG pixel map."""

    return QIcon(icon_pixmap(name, color, size))


def make_app_icon() -> QIcon:
    """Create the application icon (accent tile with a white microphone glyph)."""

    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0067C0"))
        painter.drawRoundedRect(QRectF(1, 1, size - 2, size - 2), size * 0.22, size * 0.22)
        glyph_size = int(size * 0.66)
        glyph = icon_pixmap("mic", "#FFFFFF", glyph_size, scale=1)
        painter.drawPixmap(QPointF((size - glyph_size) / 2, (size - glyph_size) / 2), glyph)
        painter.end()
        result.addPixmap(pixmap)
    return result
