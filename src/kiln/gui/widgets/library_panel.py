"""Left-hand panel listing the videos found in an opened folder."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from kiln.files.video_scanner import find_video_files
from kiln.formatting import format_size
from kiln.gui import theme

_PATH_ROLE = Qt.ItemDataRole.UserRole
_NAME_COLUMN = 0
_SIZE_COLUMN = 1


def _file_size_text(path: Path) -> str:
    try:
        return format_size(path.stat().st_size)
    except OSError:
        return "—"


def _is_checked(tree_item: QTreeWidgetItem) -> bool:
    return tree_item.checkState(_NAME_COLUMN) == Qt.CheckState.Checked


def _item_path(tree_item: QTreeWidgetItem) -> Path:
    return tree_item.data(_NAME_COLUMN, _PATH_ROLE)


class LibraryPanel(QWidget):
    open_folder_requested = Signal()
    add_files_requested = Signal()
    include_subfolders_changed = Signal(bool)
    add_paths_requested = Signal(list, object)

    def __init__(self, include_subfolders: bool) -> None:
        super().__init__()
        self.setObjectName("Panel")
        self._root: Path | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        title = QLabel("Library")
        title.setObjectName("PanelTitle")
        layout.addWidget(title)

        folder_buttons = QHBoxLayout()
        self.open_folder_button = QPushButton("Open Folder…")
        self.add_files_button = QPushButton("Add Files…")
        folder_buttons.addWidget(self.open_folder_button)
        folder_buttons.addWidget(self.add_files_button)
        layout.addLayout(folder_buttons)

        self.include_subfolders = QCheckBox("Include sub-folders")
        self.include_subfolders.setChecked(include_subfolders)
        layout.addWidget(self.include_subfolders)

        self.folder_label = QLabel("Open a folder to browse its videos.")
        self.folder_label.setObjectName("Muted")
        self.folder_label.setWordWrap(True)
        layout.addWidget(self.folder_label)

        self.name_filter = QLineEdit()
        self.name_filter.setPlaceholderText("Filter by name…")
        self.name_filter.setClearButtonEnabled(True)
        layout.addWidget(self.name_filter)

        self.file_tree = QTreeWidget()
        self.file_tree.setHeaderLabels(["Name", "Size"])
        self.file_tree.setRootIsDecorated(False)
        self.file_tree.setAlternatingRowColors(True)
        self.file_tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.file_tree.setUniformRowHeights(True)
        header = self.file_tree.header()
        header.setSectionResizeMode(_NAME_COLUMN, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(_SIZE_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        layout.addWidget(self.file_tree, 1)

        check_buttons = QHBoxLayout()
        self.check_all_button = QPushButton("Check all")
        self.check_none_button = QPushButton("Check none")
        check_buttons.addWidget(self.check_all_button)
        check_buttons.addWidget(self.check_none_button)
        layout.addLayout(check_buttons)

        selection_buttons = QHBoxLayout()
        self.check_selected_button = QPushButton("Check selected")
        self.uncheck_selected_button = QPushButton("Uncheck selected")
        for button in (self.check_selected_button, self.uncheck_selected_button):
            button.setToolTip("Drag over rows, or Shift- or Ctrl-click them, to select several")
            selection_buttons.addWidget(button)
        layout.addLayout(selection_buttons)

        add_buttons = QHBoxLayout()
        self.add_checked_button = QPushButton("Add Checked")
        self.add_all_button = QPushButton("Add All")
        self.add_all_button.setObjectName("Primary")
        add_buttons.addWidget(self.add_checked_button)
        add_buttons.addWidget(self.add_all_button)
        layout.addLayout(add_buttons)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("Muted")
        layout.addWidget(self.summary_label)

        self.open_folder_button.clicked.connect(self.open_folder_requested)
        self.add_files_button.clicked.connect(self.add_files_requested)
        self.include_subfolders.toggled.connect(self._on_include_subfolders_toggled)
        self.name_filter.textChanged.connect(self._apply_name_filter)
        self.check_all_button.clicked.connect(
            lambda: self._set_checked(self._visible_tree_items(), True)
        )
        self.check_none_button.clicked.connect(
            lambda: self._set_checked(self._visible_tree_items(), False)
        )
        self.check_selected_button.clicked.connect(
            lambda: self._set_checked(self._selected_visible_tree_items(), True)
        )
        self.uncheck_selected_button.clicked.connect(
            lambda: self._set_checked(self._selected_visible_tree_items(), False)
        )
        self.add_checked_button.clicked.connect(self._add_checked_files)
        self.add_all_button.clicked.connect(lambda: self._request_add(self._visible_paths()))
        self.file_tree.itemDoubleClicked.connect(
            lambda tree_item: self._request_add([_item_path(tree_item)])
        )
        self.file_tree.itemChanged.connect(self._update_summary)
        self.file_tree.itemSelectionChanged.connect(self._update_summary)
        self._update_buttons()

    @property
    def root(self) -> Path | None:
        return self._root

    def open_folder(self, root: Path) -> None:
        self._root = root
        self.rescan()

    def rescan(self) -> None:
        if self._root is None:
            return
        video_files = find_video_files(self._root, self.include_subfolders.isChecked())
        self.file_tree.blockSignals(True)
        self.file_tree.clear()
        for path in video_files:
            self.file_tree.addTopLevelItem(self._create_tree_item(path))
        self.file_tree.blockSignals(False)
        self.folder_label.setText(str(self._root))
        self._apply_name_filter()

    def _create_tree_item(self, path: Path) -> QTreeWidgetItem:
        assert self._root is not None
        relative_name = path.relative_to(self._root).as_posix()
        tree_item = QTreeWidgetItem([relative_name, _file_size_text(path)])
        tree_item.setData(_NAME_COLUMN, _PATH_ROLE, path)
        tree_item.setToolTip(_NAME_COLUMN, str(path))
        tree_item.setFlags(tree_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        tree_item.setCheckState(_NAME_COLUMN, Qt.CheckState.Unchecked)
        tree_item.setForeground(_SIZE_COLUMN, QColor(theme.MUTED))
        tree_item.setTextAlignment(
            _SIZE_COLUMN, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        return tree_item

    def mark_queued_paths(self, queued_paths: set[Path]) -> None:
        self.file_tree.blockSignals(True)
        for tree_item in self._tree_items():
            path = _item_path(tree_item)
            is_queued = path in queued_paths
            tree_item.setForeground(_NAME_COLUMN, QColor(theme.MUTED if is_queued else theme.TEXT))
            queued_mark = "✓ " if is_queued else ""
            tree_item.setText(_SIZE_COLUMN, queued_mark + _file_size_text(path))
        self.file_tree.blockSignals(False)

    def _tree_items(self) -> list[QTreeWidgetItem]:
        return [
            self.file_tree.topLevelItem(row) for row in range(self.file_tree.topLevelItemCount())
        ]

    def _visible_tree_items(self) -> list[QTreeWidgetItem]:
        return [tree_item for tree_item in self._tree_items() if not tree_item.isHidden()]

    def _selected_visible_tree_items(self) -> list[QTreeWidgetItem]:
        return [tree_item for tree_item in self._visible_tree_items() if tree_item.isSelected()]

    def _visible_paths(self) -> list[Path]:
        return [_item_path(tree_item) for tree_item in self._visible_tree_items()]

    def _on_include_subfolders_toggled(self, checked: bool) -> None:
        self.include_subfolders_changed.emit(checked)
        self.rescan()

    def _apply_name_filter(self) -> None:
        search_text = self.name_filter.text().strip().lower()
        for tree_item in self._tree_items():
            name = tree_item.text(_NAME_COLUMN).lower()
            tree_item.setHidden(bool(search_text) and search_text not in name)
        self._update_summary()

    def _set_checked(self, tree_items: list[QTreeWidgetItem], checked: bool) -> None:
        check_state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.file_tree.blockSignals(True)
        for tree_item in tree_items:
            tree_item.setCheckState(_NAME_COLUMN, check_state)
        self.file_tree.blockSignals(False)
        self._update_summary()

    def _checked_or_selected_paths(self) -> list[Path]:
        checked_paths = [
            _item_path(tree_item)
            for tree_item in self._visible_tree_items()
            if _is_checked(tree_item)
        ]
        return checked_paths or [
            _item_path(tree_item) for tree_item in self.file_tree.selectedItems()
        ]

    def _add_checked_files(self) -> None:
        self._request_add(self._checked_or_selected_paths())
        self._set_checked(self._visible_tree_items(), False)

    def _request_add(self, paths: list[Path]) -> None:
        if paths:
            self.add_paths_requested.emit(paths, self._root)

    def _update_summary(self, *_: object) -> None:
        visible_items = self._visible_tree_items()
        checked_count = sum(1 for tree_item in visible_items if _is_checked(tree_item))
        selected_count = len(self._selected_visible_tree_items())
        summary = f"{len(visible_items)} videos · {checked_count} checked" if self._root else ""
        if selected_count:
            summary += f" · {selected_count} selected"
        self.summary_label.setText(summary)
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_files = self.file_tree.topLevelItemCount() > 0
        for button in (
            self.check_all_button,
            self.check_none_button,
            self.add_checked_button,
            self.add_all_button,
        ):
            button.setEnabled(has_files)
        has_selection = bool(self._selected_visible_tree_items())
        self.check_selected_button.setEnabled(has_selection)
        self.uncheck_selected_button.setEnabled(has_selection)
