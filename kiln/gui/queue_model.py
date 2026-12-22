"""Table model behind the queue view, plus the status-column progress delegate."""

import itertools
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem

from kiln.core.formatting import format_change, format_duration, format_size
from kiln.core.job import Estimate
from kiln.core.queue_item import ItemStatus, QueueItem
from kiln.gui import theme

COLUMNS = ("File", "Size", "Duration", "Video", "Est. output", "Output", "Status")
COL_FILE, COL_SIZE, COL_DURATION, COL_VIDEO, COL_ESTIMATE, COL_OUTPUT, COL_STATUS = range(7)

_STATUS_COLORS = {
    ItemStatus.DONE: theme.SUCCESS,
    ItemStatus.FAILED: theme.DANGER,
    ItemStatus.UNREADABLE: theme.DANGER,
    ItemStatus.CANCELLED: theme.WARNING,
    ItemStatus.PROBING: theme.MUTED,
}

AnyIndex = QModelIndex | QPersistentModelIndex


@dataclass(frozen=True)
class QueueTotals:
    count: int
    done: int
    source_size: int
    estimated_size: int
    estimated_source_size: int
    output_size: int
    output_source_size: int


def _video_summary(item: QueueItem) -> str:
    video = item.info.video if item.info else None
    if video is None:
        return "audio only" if item.info else "—"
    width, height = video.display_size
    return f"{video.codec} · {width}×{height}"


def _size_with_change(source: int, size: int | None) -> str:
    if size is None:
        return "—"
    change = format_change(source, size)
    return f"{format_size(size)}  ({change})" if change else format_size(size)


class QueueModel(QAbstractTableModel):
    totals_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._items: list[QueueItem] = []
        self._ids = itertools.count(1)
        self.modelReset.connect(self._emit_totals)
        self.rowsInserted.connect(self._emit_totals)
        self.rowsRemoved.connect(self._emit_totals)
        self.dataChanged.connect(self._emit_totals)

    # Qt model interface

    def rowCount(self, parent: AnyIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: AnyIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0) -> object:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def data(self, index: AnyIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid():
            return None
        item = self._items[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display(item, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(item, column)
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._foreground(item, column)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (COL_SIZE, COL_DURATION):
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return item
        return None

    def _display(self, item: QueueItem, column: int) -> str:
        if column == COL_FILE:
            return item.source.name
        if column == COL_SIZE:
            return format_size(item.size)
        if column == COL_DURATION:
            return format_duration(item.info.duration if item.info else None)
        if column == COL_VIDEO:
            return _video_summary(item)
        if column == COL_ESTIMATE:
            estimate = item.estimate
            if estimate is None:
                return "—"
            if estimate.size is None:
                return "Not possible"
            return "≈ " + _size_with_change(item.size, estimate.size)
        if column == COL_OUTPUT:
            return _size_with_change(item.size, item.output_size)
        return item.message or item.status.value

    def _tooltip(self, item: QueueItem, column: int) -> str | None:
        if column == COL_FILE:
            tracks = "" if item.selected_tracks is None else "\nCustom track selection"
            return f"{item.source}{tracks}"
        if column == COL_ESTIMATE and item.estimate:
            lines = [item.estimate.error] if item.estimate.error else []
            return "\n".join(lines + list(item.estimate.warnings)) or None
        if column == COL_OUTPUT and item.outputs:
            return "\n".join(str(p) for p in item.outputs)
        if column == COL_STATUS and item.message:
            return item.message
        return None

    def _foreground(self, item: QueueItem, column: int) -> QColor | None:
        if column == COL_ESTIMATE and item.estimate and item.estimate.error:
            return QColor(theme.DANGER)
        if column == COL_ESTIMATE and item.estimate and item.estimate.warnings:
            return QColor(theme.WARNING)
        if column in (COL_SIZE, COL_DURATION, COL_VIDEO):
            return QColor(theme.MUTED)
        if column == COL_STATUS and item.status in _STATUS_COLORS:
            return QColor(_STATUS_COLORS[item.status])
        return None

    # Queue operations

    @property
    def items(self) -> list[QueueItem]:
        return list(self._items)

    def item_at(self, row: int) -> QueueItem:
        return self._items[row]

    def find(self, item_id: int) -> QueueItem | None:
        return next((item for item in self._items if item.id == item_id), None)

    def contains_source(self, path: Path) -> bool:
        return any(item.source == path and not item.is_finished for item in self._items)

    def add(self, files: Iterable[tuple[Path, Path | None]]) -> list[QueueItem]:
        new_items = []
        for path, root in files:
            if self.contains_source(path):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            new_items.append(QueueItem(next(self._ids), path, root, size))
        if new_items:
            first = len(self._items)
            self.beginInsertRows(QModelIndex(), first, first + len(new_items) - 1)
            self._items.extend(new_items)
            self.endInsertRows()
        return new_items

    def refresh(self, item: QueueItem) -> None:
        row = self._items.index(item)
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    def remove_rows(self, rows: Iterable[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if self._items[row].status is ItemStatus.PROCESSING:
                continue
            self.beginRemoveRows(QModelIndex(), row, row)
            del self._items[row]
            self.endRemoveRows()

    def remove_where(self, predicate: Callable[[QueueItem], bool]) -> None:
        self.remove_rows(i for i, item in enumerate(self._items) if predicate(item))

    def move(self, row: int, delta: int) -> int:
        target = row + delta
        if not (0 <= row < len(self._items) and 0 <= target < len(self._items)):
            return row
        destination = target + 1 if delta > 0 else target
        self.beginMoveRows(QModelIndex(), row, row, QModelIndex(), destination)
        self._items.insert(target, self._items.pop(row))
        self.endMoveRows()
        return target

    def next_ready(self) -> QueueItem | None:
        return next((item for item in self._items if item.status is ItemStatus.READY), None)

    def update_estimates(self, estimate: Callable[[QueueItem], Estimate | None]) -> None:
        for item in self._items:
            if item.info is not None and not item.is_finished:
                item.estimate = estimate(item)
        if self._items:
            self.dataChanged.emit(
                self.index(0, COL_ESTIMATE), self.index(len(self._items) - 1, COL_ESTIMATE)
            )

    def totals(self) -> QueueTotals:
        estimated = [i for i in self._items if i.estimate and i.estimate.size is not None]
        finished = [i for i in self._items if i.status is ItemStatus.DONE]
        return QueueTotals(
            count=len(self._items),
            done=len(finished),
            source_size=sum(i.size for i in self._items),
            estimated_size=sum(i.estimate.size or 0 for i in estimated if i.estimate),
            estimated_source_size=sum(i.size for i in estimated),
            output_size=sum(i.output_size or 0 for i in finished),
            output_source_size=sum(i.size for i in finished),
        )

    def _emit_totals(self, *_: object) -> None:
        self.totals_changed.emit(self.totals())


class StatusDelegate(QStyledItemDelegate):
    """Draws a slim progress bar behind the status text of a processing item."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: AnyIndex) -> None:
        item: QueueItem = index.data(Qt.ItemDataRole.UserRole)
        if item.status is not ItemStatus.PROCESSING:
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(6, 7, -6, -7)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BORDER))
        painter.drawRoundedRect(rect, 6, 6)
        filled = QRectF(rect)
        filled.setWidth(max(rect.height(), rect.width() * item.progress))
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRoundedRect(filled, 6, 6)
        painter.setPen(QColor("#ffffff"))
        text = f"{item.progress * 100:.0f}%  {item.message}"
        painter.drawText(rect.adjusted(8, 0, -4, 0), int(Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()
