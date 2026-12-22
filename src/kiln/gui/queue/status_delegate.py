"""Draws a slim progress bar behind the status text of a processing item."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem

from kiln.gui import theme
from kiln.gui.queue.model import ModelIndex
from kiln.jobs.queue_item import QueueItem, QueueItemStatus

_BAR_CORNER_RADIUS = 6


class ProgressStatusDelegate(QStyledItemDelegate):
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: ModelIndex) -> None:
        item: QueueItem = index.data(Qt.ItemDataRole.UserRole)
        if item.status is not QueueItemStatus.PROCESSING:
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(option.rect).adjusted(6, 7, -6, -7)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BORDER))
        painter.drawRoundedRect(track, _BAR_CORNER_RADIUS, _BAR_CORNER_RADIUS)
        filled = QRectF(track)
        filled.setWidth(max(track.height(), track.width() * item.progress))
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRoundedRect(filled, _BAR_CORNER_RADIUS, _BAR_CORNER_RADIUS)
        painter.setPen(QColor("#ffffff"))
        text = f"{item.progress * 100:.0f}%  {item.status_message}"
        text_area = track.adjusted(8, 0, -4, 0)
        painter.drawText(text_area, int(Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()
