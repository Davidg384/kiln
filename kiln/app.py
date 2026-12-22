"""Application entry point."""

import sys

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication

from kiln import APP_NAME
from kiln.core.settings import load_settings
from kiln.gui import theme
from kiln.gui.main_window import MainWindow


def _app_icon() -> QIcon:
    size = 256
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.ACCENT))
    painter.drawRoundedRect(QRectF(8, 8, size - 16, size - 16), 56, 56)
    triangle = QPainterPath(QPointF(100, 74))
    triangle.lineTo(QPointF(190, 128))
    triangle.lineTo(QPointF(100, 182))
    triangle.closeSubpath()
    painter.setBrush(QColor("white"))
    painter.drawPath(triangle)
    painter.end()
    return QIcon(pixmap)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(_app_icon())
    theme.apply_theme(app)
    window = MainWindow(load_settings())
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
