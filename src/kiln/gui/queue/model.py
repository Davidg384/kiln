"""Table model behind the queue view."""

import itertools
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt, Signal
from PySide6.QtGui import QColor

from kiln.formatting import format_duration, format_frame_rate, format_size, format_size_change
from kiln.gui import theme
from kiln.jobs.job import JobEstimate
from kiln.jobs.queue_item import QueueItem, QueueItemStatus

ModelIndex = QModelIndex | QPersistentModelIndex


class QueueColumn(IntEnum):
    FILE = 0
    SIZE = 1
    DURATION = 2
    VIDEO = 3
    ESTIMATE = 4
    TIME_ESTIMATE = 5
    OUTPUT = 6
    STATUS = 7


COLUMN_TITLES = {
    QueueColumn.FILE: "File",
    QueueColumn.SIZE: "Size",
    QueueColumn.DURATION: "Duration",
    QueueColumn.VIDEO: "Video",
    QueueColumn.ESTIMATE: "Est. output",
    QueueColumn.TIME_ESTIMATE: "Est. time",
    QueueColumn.OUTPUT: "Output",
    QueueColumn.STATUS: "Status",
}

_STATUS_COLORS = {
    QueueItemStatus.DONE: theme.SUCCESS,
    QueueItemStatus.SKIPPED: theme.MUTED,
    QueueItemStatus.FAILED: theme.DANGER,
    QueueItemStatus.UNREADABLE: theme.DANGER,
    QueueItemStatus.CANCELLED: theme.WARNING,
    QueueItemStatus.PROBING: theme.MUTED,
}
_MUTED_COLUMNS = (QueueColumn.SIZE, QueueColumn.DURATION, QueueColumn.VIDEO)
_RIGHT_ALIGNED_COLUMNS = (QueueColumn.SIZE, QueueColumn.DURATION, QueueColumn.TIME_ESTIMATE)
_MISSING_VALUE = "—"


@dataclass(frozen=True)
class QueueTotals:
    count: int
    done: int
    source_size: int
    estimated_size: int
    estimated_source_size: int
    output_size: int
    output_source_size: int
    estimated_seconds: float = 0.0
    seconds_measured: bool = True


def _video_summary(item: QueueItem) -> str:
    video = item.media_info.video_stream if item.media_info else None
    if video is None:
        return "audio only" if item.media_info else _MISSING_VALUE
    width, height = video.display_size
    return f"{video.codec} · {width}×{height} · {format_frame_rate(video.fps)}"


def _size_with_change(source_size: int, size: int | None) -> str:
    if size is None:
        return _MISSING_VALUE
    change = format_size_change(source_size, size)
    return f"{format_size(size)}  ({change})" if change else format_size(size)


def _estimate_text(item: QueueItem) -> str:
    estimate = item.estimate
    if estimate is None:
        return _MISSING_VALUE
    if estimate.size is None:
        return "Not possible"
    return "≈ " + _size_with_change(item.source_size, estimate.size)


def _time_estimate_text(item: QueueItem) -> str:
    estimate = item.estimate
    if item.is_finished or estimate is None or estimate.seconds is None:
        return _MISSING_VALUE
    return "≈ " + format_duration(estimate.seconds)


def _waiting_time_estimates(items: Iterable[QueueItem]) -> list[JobEstimate]:
    return [
        item.estimate
        for item in items
        if not item.is_finished and item.estimate and item.estimate.seconds is not None
    ]


class QueueModel(QAbstractTableModel):
    totals_changed = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._items: list[QueueItem] = []
        self._next_item_ids = itertools.count(1)
        self.modelReset.connect(self._emit_totals)
        self.rowsInserted.connect(self._emit_totals)
        self.rowsRemoved.connect(self._emit_totals)
        self.dataChanged.connect(self._emit_totals)

    def rowCount(self, parent: ModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: ModelIndex = QModelIndex()) -> int:  # noqa: B008
        return 0 if parent.isValid() else len(QueueColumn)

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = 0) -> object:
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMN_TITLES[QueueColumn(section)]
        return None

    def data(self, index: ModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> object:
        if not index.isValid():
            return None
        item = self._items[index.row()]
        column = QueueColumn(index.column())
        if role == Qt.ItemDataRole.DisplayRole:
            return self._display_text(item, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(item, column)
        if role == Qt.ItemDataRole.ForegroundRole:
            return self._foreground_color(item, column)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in _RIGHT_ALIGNED_COLUMNS:
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        if role == Qt.ItemDataRole.UserRole:
            return item
        return None

    def _display_text(self, item: QueueItem, column: QueueColumn) -> str:
        if column == QueueColumn.FILE:
            return item.source_path.name
        if column == QueueColumn.SIZE:
            return format_size(item.source_size)
        if column == QueueColumn.DURATION:
            return format_duration(item.media_info.duration if item.media_info else None)
        if column == QueueColumn.VIDEO:
            return _video_summary(item)
        if column == QueueColumn.ESTIMATE:
            return _estimate_text(item)
        if column == QueueColumn.TIME_ESTIMATE:
            return _time_estimate_text(item)
        if column == QueueColumn.OUTPUT:
            return _size_with_change(item.source_size, item.output_size)
        return item.status_message or item.status.value

    def _tooltip(self, item: QueueItem, column: QueueColumn) -> str | None:
        if column == QueueColumn.FILE:
            track_note = "" if item.selected_tracks is None else "\nCustom track selection"
            return f"{item.source_path}{track_note}"
        if column == QueueColumn.ESTIMATE and item.estimate:
            estimate = item.estimate
            lines = [estimate.error] if estimate.error else []
            return "\n".join(lines + list(estimate.warnings)) or None
        if column == QueueColumn.TIME_ESTIMATE and item.estimate and item.estimate.seconds:
            if item.estimate.seconds_measured:
                return "Based on how fast this computer encoded earlier files"
            return "Rough: Kiln hasn't timed this encoder and speed on this computer yet"
        if column == QueueColumn.OUTPUT and item.output_paths:
            return "\n".join(str(path) for path in item.output_paths)
        if column == QueueColumn.STATUS and item.status_message:
            return item.status_message
        return None

    def _foreground_color(self, item: QueueItem, column: QueueColumn) -> QColor | None:
        estimate = item.estimate
        if column == QueueColumn.ESTIMATE and estimate and estimate.error:
            return QColor(theme.DANGER)
        if column == QueueColumn.ESTIMATE and estimate and estimate.warnings:
            return QColor(theme.WARNING)
        if column in _MUTED_COLUMNS:
            return QColor(theme.MUTED)
        if column == QueueColumn.STATUS and item.status in _STATUS_COLORS:
            return QColor(_STATUS_COLORS[item.status])
        return None

    @property
    def items(self) -> list[QueueItem]:
        return list(self._items)

    def item_at(self, row: int) -> QueueItem:
        return self._items[row]

    def find_item(self, item_id: int) -> QueueItem | None:
        return next((item for item in self._items if item.item_id == item_id), None)

    def has_unfinished_source(self, path: Path) -> bool:
        return any(item.source_path == path and not item.is_finished for item in self._items)

    def add_files(self, files: Iterable[tuple[Path, Path | None]]) -> list[QueueItem]:
        new_items = []
        for path, source_root in files:
            if self.has_unfinished_source(path):
                continue
            try:
                file_size = path.stat().st_size
            except OSError:
                continue
            new_items.append(QueueItem(next(self._next_item_ids), path, source_root, file_size))
        if new_items:
            first_row = len(self._items)
            self.beginInsertRows(QModelIndex(), first_row, first_row + len(new_items) - 1)
            self._items.extend(new_items)
            self.endInsertRows()
        return new_items

    def refresh_item(self, item: QueueItem) -> None:
        row = self._items.index(item)
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(QueueColumn) - 1))

    def remove_rows(self, rows: Iterable[int]) -> None:
        for row in sorted(set(rows), reverse=True):
            if self._items[row].status is QueueItemStatus.PROCESSING:
                continue
            self.beginRemoveRows(QModelIndex(), row, row)
            del self._items[row]
            self.endRemoveRows()

    def remove_where(self, predicate: Callable[[QueueItem], bool]) -> None:
        self.remove_rows(row for row, item in enumerate(self._items) if predicate(item))

    def move_row(self, row: int, offset: int) -> int:
        target_row = row + offset
        if not (0 <= row < len(self._items) and 0 <= target_row < len(self._items)):
            return row
        destination = target_row + 1 if offset > 0 else target_row
        self.beginMoveRows(QModelIndex(), row, row, QModelIndex(), destination)
        self._items.insert(target_row, self._items.pop(row))
        self.endMoveRows()
        return target_row

    def next_ready_item(self) -> QueueItem | None:
        return next((item for item in self._items if item.status is QueueItemStatus.READY), None)

    def update_estimates(self, estimate_item: Callable[[QueueItem], JobEstimate | None]) -> None:
        for item in self._items:
            if item.media_info is not None and not item.is_finished:
                item.estimate = estimate_item(item)
        if self._items:
            last_row = len(self._items) - 1
            self.dataChanged.emit(
                self.index(0, QueueColumn.ESTIMATE),
                self.index(last_row, QueueColumn.TIME_ESTIMATE),
            )

    def totals(self) -> QueueTotals:
        estimated_items = [
            item for item in self._items if item.estimate and item.estimate.size is not None
        ]
        done_items = [item for item in self._items if item.status is QueueItemStatus.DONE]
        time_estimates = _waiting_time_estimates(self._items)
        return QueueTotals(
            count=len(self._items),
            done=len(done_items),
            source_size=sum(item.source_size for item in self._items),
            estimated_size=sum(
                item.estimate.size or 0 for item in estimated_items if item.estimate
            ),
            estimated_source_size=sum(item.source_size for item in estimated_items),
            output_size=sum(item.output_size or 0 for item in done_items),
            output_source_size=sum(item.source_size for item in done_items),
            estimated_seconds=sum(estimate.seconds or 0.0 for estimate in time_estimates),
            seconds_measured=all(estimate.seconds_measured for estimate in time_estimates),
        )

    def _emit_totals(self, *_: object) -> None:
        self.totals_changed.emit(self.totals())
