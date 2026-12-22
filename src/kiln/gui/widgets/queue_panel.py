"""Centre panel: the queue table, its actions and the size totals."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from kiln.formatting import format_duration, format_size, format_size_change
from kiln.gui.queue.model import QueueColumn, QueueModel, QueueTotals
from kiln.gui.queue.status_delegate import ProgressStatusDelegate
from kiln.gui.widgets.common import StatTile
from kiln.jobs.queue_item import QueueItemStatus

_ROW_HEIGHT = 34
_STATUS_COLUMN_WIDTH = 190


class QueuePanel(QWidget):
    track_selection_requested = Signal(int)
    open_folder_requested = Signal(int)

    def __init__(self, model: QueueModel) -> None:
        super().__init__()
        self.setObjectName("Panel")
        self._model = model

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addLayout(self._build_header())
        self.table = self._build_table(model)
        self.empty_hint = QLabel(
            "Add videos from the library, use Add Files…, or drop files and folders here."
        )
        self.empty_hint.setObjectName("Muted")
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.empty_hint)
        layout.addLayout(self._build_stat_tiles())

        self.tracks_button.clicked.connect(self._request_track_selection)
        self.open_folder_button.clicked.connect(self._request_open_folder)
        self.move_up_button.clicked.connect(lambda: self._move_selected_row(-1))
        self.move_down_button.clicked.connect(lambda: self._move_selected_row(1))
        self.requeue_button.clicked.connect(self._requeue_selected)
        self.remove_button.clicked.connect(self._remove_selected)
        self.clear_finished_button.clicked.connect(
            lambda: model.remove_where(lambda item: item.is_finished)
        )
        self.clear_all_button.clicked.connect(lambda: model.remove_where(lambda _: True))
        self.table.doubleClicked.connect(self._request_track_selection)
        self.table.selectionModel().selectionChanged.connect(self._update_buttons)
        model.totals_changed.connect(self.show_totals)
        model.totals_changed.connect(self._update_buttons)
        self.show_totals(model.totals())

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        title = QLabel("Queue")
        title.setObjectName("PanelTitle")
        header.addWidget(title)
        header.addStretch()
        self.tracks_button = QPushButton("Tracks…")
        self.tracks_button.setToolTip("Choose which tracks of the selected MKV file are extracted")
        self.open_folder_button = QPushButton("Open Folder")
        self.open_folder_button.setToolTip(
            "Open the folder the selected file's output is written to"
        )
        self.move_up_button = QPushButton("↑")
        self.move_down_button = QPushButton("↓")
        self.requeue_button = QPushButton("Requeue")
        self.requeue_button.setToolTip("Put finished, failed or cancelled items back in the queue")
        self.remove_button = QPushButton("Remove")
        self.clear_finished_button = QPushButton("Clear Finished")
        self.clear_all_button = QPushButton("Clear All")
        self.clear_all_button.setObjectName("Danger")
        for button in (
            self.tracks_button,
            self.open_folder_button,
            self.move_up_button,
            self.move_down_button,
            self.requeue_button,
            self.remove_button,
            self.clear_finished_button,
            self.clear_all_button,
        ):
            header.addWidget(button)
        return header

    def _build_table(self, model: QueueModel) -> QTableView:
        table = QTableView()
        table.setModel(model)
        table.setItemDelegateForColumn(QueueColumn.STATUS, ProgressStatusDelegate(table))
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.setWordWrap(False)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(_ROW_HEIGHT)
        column_header = table.horizontalHeader()
        column_header.setHighlightSections(False)
        column_header.setDefaultAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        for column in QueueColumn:
            column_header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        column_header.setSectionResizeMode(QueueColumn.FILE, QHeaderView.ResizeMode.Stretch)
        column_header.setSectionResizeMode(QueueColumn.STATUS, QHeaderView.ResizeMode.Fixed)
        column_header.resizeSection(QueueColumn.STATUS, _STATUS_COLUMN_WIDTH)
        table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        return table

    def _build_stat_tiles(self) -> QHBoxLayout:
        tiles = QHBoxLayout()
        tiles.setSpacing(10)
        self.files_tile = StatTile("Files")
        self.source_tile = StatTile("Source size")
        self.estimate_tile = StatTile("Estimated output")
        self.output_tile = StatTile("Actual output")
        self.time_tile = StatTile("Estimated time")
        for tile in (
            self.files_tile,
            self.source_tile,
            self.estimate_tile,
            self.output_tile,
            self.time_tile,
        ):
            tiles.addWidget(tile)
        return tiles

    def selected_rows(self) -> list[int]:
        return sorted({index.row() for index in self.table.selectionModel().selectedRows()})

    def show_totals(self, totals: QueueTotals) -> None:
        self.empty_hint.setVisible(totals.count == 0)
        self.files_tile.show_value(str(totals.count), f"{totals.done} done" if totals.count else "")
        self.source_tile.show_value(format_size(totals.source_size) if totals.count else "—")
        if totals.estimated_source_size:
            change = format_size_change(totals.estimated_source_size, totals.estimated_size)
            self.estimate_tile.show_value(
                f"≈ {format_size(totals.estimated_size)}", f"{change} vs source"
            )
        else:
            self.estimate_tile.show_value("—")
        if totals.done:
            change = format_size_change(totals.output_source_size, totals.output_size)
            self.output_tile.show_value(
                format_size(totals.output_size),
                f"{change} vs {format_size(totals.output_source_size)} processed",
            )
        else:
            self.output_tile.show_value("—", "")
        if totals.estimated_seconds:
            note = (
                "for unfinished files" if totals.seconds_measured else "rough, for unfinished files"
            )
            self.time_tile.show_value(f"≈ {format_duration(totals.estimated_seconds)}", note)
        else:
            self.time_tile.show_value("—", "")

    def _request_track_selection(self) -> None:
        rows = self.selected_rows()
        if len(rows) == 1:
            self.track_selection_requested.emit(self._model.item_at(rows[0]).item_id)

    def _request_open_folder(self) -> None:
        rows = self.selected_rows()
        if len(rows) == 1:
            self.open_folder_requested.emit(self._model.item_at(rows[0]).item_id)

    def _move_selected_row(self, offset: int) -> None:
        rows = self.selected_rows()
        if len(rows) != 1:
            return
        target_row = self._model.move_row(rows[0], offset)
        self.table.selectRow(target_row)

    def _requeue_selected(self) -> None:
        for row in self.selected_rows():
            item = self._model.item_at(row)
            if item.is_finished:
                item.requeue()
                self._model.refresh_item(item)

    def _remove_selected(self) -> None:
        self._model.remove_rows(self.selected_rows())

    def _update_buttons(self, *_: object) -> None:
        row_count = self._model.rowCount()
        selected_items = [
            self._model.item_at(row) for row in self.selected_rows() if row < row_count
        ]
        single_selection = len(selected_items) == 1
        self.tracks_button.setEnabled(
            single_selection
            and selected_items[0].is_mkv
            and selected_items[0].media_info is not None
        )
        self.open_folder_button.setEnabled(single_selection)
        self.move_up_button.setEnabled(single_selection)
        self.move_down_button.setEnabled(single_selection)
        self.requeue_button.setEnabled(any(item.is_finished for item in selected_items))
        self.remove_button.setEnabled(
            any(item.status is not QueueItemStatus.PROCESSING for item in selected_items)
        )
        self.clear_finished_button.setEnabled(any(item.is_finished for item in self._model.items))
        self.clear_all_button.setEnabled(row_count > 0)
