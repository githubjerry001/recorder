"""Generate MSIX tile assets and the runtime app icon inputs from one vector source."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from recorder.ui.icons import _BODIES  # noqa: E402, PLC2701 - reuse the app's own glyph

ASSETS = ROOT / "packaging" / "windows" / "Assets"
MIC_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
    'fill="none" stroke="#FFFFFF" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
    + _BODIES["mic"].format(c="#FFFFFF")
    + "</svg>"
)


def tile(width: int, height: int, radius: float | None = None) -> QImage:
    """Render a blue tile with the white microphone glyph at the requested dimensions."""

    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#0067C0"))
    corner = min(width, height) * (radius if radius is not None else 0.22)
    painter.drawRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), corner, corner)
    glyph_size = min(width, height) * 0.64
    left = (width - glyph_size) / 2.0
    top = (height - glyph_size) / 2.0
    renderer = QSvgRenderer(QByteArray(MIC_SVG.encode("utf-8")))
    renderer.render(painter, QRectF(left, top, glyph_size, glyph_size))
    painter.end()
    return image


def main() -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    outputs = {
        "StoreLogo.png": (50, 50),
        "Square44x44Logo.png": (44, 44),
        "Square150x150Logo.png": (150, 150),
        "Square310x310Logo.png": (310, 310),
        "Wide310x150Logo.png": (310, 150),
        "SplashScreen.png": (620, 300),
    }
    for name, (width, height) in outputs.items():
        target = ASSETS / name
        if not tile(width, height).save(str(target), "PNG"):
            raise RuntimeError(f"Unable to write {target}")
    print(f"Generated {len(outputs)} assets in {ASSETS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
