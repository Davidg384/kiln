"""The application's window icon, drawn at runtime."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap

from kiln.gui import theme

_ICON_SIZE = 256
_BACKGROUND_INSET = 8
_CORNER_RADIUS = 56


def _play_triangle() -> QPainterPath:
    triangle = QPainterPath(QPointF(100, 74))
    triangle.lineTo(QPointF(190, 128))
    triangle.lineTo(QPointF(100, 182))
    triangle.closeSubpath()
    return triangle


def create_app_icon() -> QIcon:
    pixmap = QPixmap(_ICON_SIZE, _ICON_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(theme.ACCENT))
    background_extent = _ICON_SIZE - 2 * _BACKGROUND_INSET
    background = QRectF(_BACKGROUND_INSET, _BACKGROUND_INSET, background_extent, background_extent)
    painter.drawRoundedRect(background, _CORNER_RADIUS, _CORNER_RADIUS)
    painter.setBrush(QColor("white"))
    painter.drawPath(_play_triangle())
    painter.end()
    return QIcon(pixmap)
