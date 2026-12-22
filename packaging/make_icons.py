"""Render the app icon's SVG into the files desktop shortcuts use.

Run it after changing src/kiln/gui/assets/kiln.svg:

    python packaging/make_icons.py

It writes packaging/icons/kiln.ico (Windows), kiln.png (Linux) and kiln.icns (macOS).
"""

import os
import struct
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
SVG_PATH = ROOT / "src" / "kiln" / "gui" / "assets" / "kiln.svg"
ICONS = ROOT / "packaging" / "icons"
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
ICNS_TYPES = {b"icp4": 16, b"icp5": 32, b"icp6": 64, b"ic07": 128, b"ic08": 256, b"ic09": 512}
PNG_SIZE = 512


def _png(renderer: QSvgRenderer, size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter)
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _ico(images: dict[int, bytes]) -> bytes:
    """An ICO file holding one PNG per size, which Windows Vista and later read."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, png in images.items():
        dimension = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dimension, dimension, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
        data += png
    return header + entries + data


def _icns(images: dict[bytes, bytes]) -> bytes:
    body = b"".join(struct.pack(">4sI", kind, len(png) + 8) + png for kind, png in images.items())
    return struct.pack(">4sI", b"icns", len(body) + 8) + body


def main() -> int:
    application = QGuiApplication(sys.argv)
    renderer = QSvgRenderer(str(SVG_PATH))
    if not renderer.isValid():
        print(f"Could not read {SVG_PATH}", file=sys.stderr)
        return 1
    ICONS.mkdir(parents=True, exist_ok=True)
    (ICONS / "kiln.png").write_bytes(_png(renderer, PNG_SIZE))
    (ICONS / "kiln.ico").write_bytes(_ico({size: _png(renderer, size) for size in ICO_SIZES}))
    icns_images = {kind: _png(renderer, size) for kind, size in ICNS_TYPES.items()}
    (ICONS / "kiln.icns").write_bytes(_icns(icns_images))
    del application
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
