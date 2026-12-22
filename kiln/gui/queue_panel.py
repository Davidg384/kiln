"""Centre panel: the queue table, its actions and the size totals."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from kiln.core.formatting import format_change, format_size
from kiln.core.queue_item import ItemStatus
from kiln.gui.queue_model import (
    COL_FILE,
    COL_STATUS,
    QueueModel,
    QueueTotals,
    StatusDelegate,
)


class StatTile(QFrame):
    def __init__(self, caption: str) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)
        self._caption = QLabel(caption.upper())
        self._caption.setObjectName("StatCaption")
        self._value = QLabel("—")
        self._value.setObjectName("StatValue")
        self._detail = QLabel("")
        self._detail.setObjectName("Muted")
        layout.addWidget(self._caption)
        layout.addWidget(self._value)
        layout.addWidget(self._detail)

    def set(self, value: str, detail: str = "") -> None:
        self._value.setText(value)
        self._detail.setText(detail)


class QueuePanel(QWidget):
    tracks_requested = Signal(int)

    def __init__(self, model: QueueModel) -> None:
        super().__init__()
        self.setObjectName("Panel")
        self._model = model

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        header = QHBoxLayout()
        title = QLabel("Queue")
        title.setObjectName("PanelTitle")
        header.addWidget(title)
        header.addStretch()
        self.tracks = QPushButton("Tracks…")
        self.tracks.setToolTip("Choose which tracks of the selected MKV file are extracted")
        self.move_up = QPushButton("↑")
        self.move_down = QPushButton("↓")
        self.requeue = QPushButton("Requeue")
        self.requeue.setToolTip("Put finished, failed or cancelled items back in the queue")
        self.remove = QPushButton("Remove")
        self.clear_finished = QPushButton("Clear Finished")
        self.clear_all = QPushButton("Clear All")
        self.clear_all.setObjectName("Danger")
        for button in (
            self.tracks,
            self.move_up,
            self.move_down,
            self.requeue,
            self.remove,
            self.clear_finished,
            self.clear_all,
        ):
            header.addWidget(button)
        layout.addLayout(header)

        self.table = QTableView()
        self.table.setModel(model)
        self.table.setItemDelegateForColumn(COL_STATUS, StatusDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(34)
        horizontal = self.table.horizontalHeader()
        horizontal.setHighlightSections(False)
        horizontal.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for column in range(model.columnCount()):
            horizontal.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        horizontal.setSectionResizeMode(COL_FILE, QHeaderView.ResizeMode.Stretch)
        horizontal.setSectionResizeMode(COL_STATUS, QHeaderView.ResizeMode.Fixed)
        horizontal.resizeSection(COL_STATUS, 190)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.empty_hint = QLabel(
            "Add videos from the library, use Add Files…, or drop files and folders here."
        )
        self.empty_hint.setObjectName("Muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.empty_hint)

        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.files_tile = StatTile("Files")
        self.source_tile = StatTile("Source size")
        self.estimate_tile = StatTile("Estimated output")
        self.output_tile = StatTile("Actual output")
        for tile in (self.files_tile, self.source_tile, self.estimate_tile, self.output_tile):
            tiles.addWidget(tile)
        layout.addLayout(tiles)

        self.tracks.clicked.connect(self._request_tracks)
        self.move_up.clicked.connect(lambda: self._move(-1))
        self.move_down.clicked.connect(lambda: self._move(1))
        self.requeue.clicked.connect(self._requeue)
        self.remove.clicked.connect(self._remove_selected)
        self.clear_finished.clicked.connect(lambda: model.remove_where(lambda i: i.is_finished))
        self.clear_all.clicked.connect(lambda: model.remove_where(lambda _: True))
        self.table.doubleClicked.connect(self._request_tracks)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)
        model.totals_changed.connect(self.show_totals)
        model.totals_changed.connect(self._update_buttons)
        self.show_totals(model.totals())

    def selected_rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectionModel().selectedRows()})

    def show_totals(self, totals: QueueTotals) -> None:
        self.empty_hint.setVisible(totals.count == 0)
        self.files_tile.set(str(totals.count), f"{totals.done} done" if totals.count else "")
        self.source_tile.set(format_size(totals.source_size) if totals.count else "—")
        if totals.estimated_source_size:
            change = format_change(totals.estimated_source_size, totals.estimated_size)
            self.estimate_tile.set(f"≈ {format_size(totals.estimated_size)}", f"{change} vs source")
        else:
            self.estimate_tile.set("—")
        if totals.done:
            change = format_change(totals.output_source_size, totals.output_size)
            self.output_tile.set(
                format_size(totals.output_size),
                f"{change} vs {format_size(totals.output_source_size)} processed",
            )
        else:
            self.output_tile.set("—", "")

    def _request_tracks(self) -> None:
        rows = self.selected_rows()
        if len(rows) == 1:
            self.tracks_requested.emit(self._model.item_at(rows[0]).id)

    def _move(self, delta: int) -> None:
        rows = self.selected_rows()
        if len(rows) != 1:
            return
        target = self._model.move(rows[0], delta)
        self.table.selectRow(target)

    def _requeue(self) -> None:
        for row in self.selected_rows():
            item = self._model.item_at(row)
            if item.is_finished:
                item.requeue()
                self._model.refresh(item)

    def _remove_selected(self) -> None:
        self._model.remove_rows(self.selected_rows())

    def _update_buttons(self, *_: object) -> None:
        rows = self.selected_rows()
        items = [self._model.item_at(r) for r in rows if r < self._model.rowCount()]
        single = len(items) == 1
        self.tracks.setEnabled(single and items[0].is_mkv and items[0].info is not None)
        self.move_up.setEnabled(single)
        self.move_down.setEnabled(single)
        self.requeue.setEnabled(any(i.is_finished for i in items))
        self.remove.setEnabled(any(i.status is not ItemStatus.PROCESSING for i in items))
        has_items = self._model.rowCount() > 0
        self.clear_finished.setEnabled(any(i.is_finished for i in self._model.items))
        self.clear_all.setEnabled(has_items)
