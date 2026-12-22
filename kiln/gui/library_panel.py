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

from kiln.core.formatting import format_size
from kiln.core.scanner import scan_directory
from kiln.gui import theme

_PATH_ROLE = Qt.ItemDataRole.UserRole


class LibraryPanel(QWidget):
    open_folder_requested = Signal()
    add_files_requested = Signal()
    include_subfolders_changed = Signal(bool)
    add_requested = Signal(list, object)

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

        buttons = QHBoxLayout()
        self.open_folder = QPushButton("Open Folder…")
        self.add_files = QPushButton("Add Files…")
        buttons.addWidget(self.open_folder)
        buttons.addWidget(self.add_files)
        layout.addLayout(buttons)

        self.include_subfolders = QCheckBox("Include sub-folders")
        self.include_subfolders.setChecked(include_subfolders)
        layout.addWidget(self.include_subfolders)

        self.folder_label = QLabel("Open a folder to browse its videos.")
        self.folder_label.setObjectName("Muted")
        self.folder_label.setWordWrap(True)
        layout.addWidget(self.folder_label)

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by name…")
        self.filter.setClearButtonEnabled(True)
        layout.addWidget(self.filter)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Name", "Size"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setUniformRowHeights(True)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        layout.addWidget(self.tree, 1)

        selection = QHBoxLayout()
        self.check_all = QPushButton("Check all")
        self.check_none = QPushButton("Check none")
        selection.addWidget(self.check_all)
        selection.addWidget(self.check_none)
        layout.addLayout(selection)

        adding = QHBoxLayout()
        self.add_checked = QPushButton("Add Checked")
        self.add_all = QPushButton("Add All")
        self.add_all.setObjectName("Primary")
        adding.addWidget(self.add_checked)
        adding.addWidget(self.add_all)
        layout.addLayout(adding)
        self.summary = QLabel()
        self.summary.setObjectName("Muted")
        layout.addWidget(self.summary)

        self.open_folder.clicked.connect(self.open_folder_requested)
        self.add_files.clicked.connect(self.add_files_requested)
        self.include_subfolders.toggled.connect(self._on_include_subfolders)
        self.filter.textChanged.connect(self._apply_filter)
        self.check_all.clicked.connect(lambda: self._set_all_checked(True))
        self.check_none.clicked.connect(lambda: self._set_all_checked(False))
        self.add_checked.clicked.connect(self._add_checked)
        self.add_all.clicked.connect(lambda: self._emit_add(self._visible_paths()))
        self.tree.itemDoubleClicked.connect(lambda item: self._emit_add([item.data(0, _PATH_ROLE)]))
        self.tree.itemChanged.connect(self._update_summary)
        self._update_buttons()

    @property
    def root(self) -> Path | None:
        return self._root

    def open(self, root: Path) -> None:
        self._root = root
        self.rescan()

    def rescan(self) -> None:
        if self._root is None:
            return
        files = scan_directory(self._root, self.include_subfolders.isChecked())
        self.tree.blockSignals(True)
        self.tree.clear()
        for path in files:
            item = QTreeWidgetItem([path.relative_to(self._root).as_posix(), _safe_size(path)])
            item.setData(0, _PATH_ROLE, path)
            item.setToolTip(0, str(path))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Unchecked)
            item.setForeground(1, QColor(theme.MUTED))
            item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        self.folder_label.setText(str(self._root))
        self._apply_filter()

    def mark_queued(self, queued: set[Path]) -> None:
        self.tree.blockSignals(True)
        for item in self._items():
            in_queue = item.data(0, _PATH_ROLE) in queued
            item.setForeground(0, QColor(theme.MUTED if in_queue else theme.TEXT))
            item.setText(1, ("✓ " if in_queue else "") + _safe_size(item.data(0, _PATH_ROLE)))
        self.tree.blockSignals(False)

    def _items(self) -> list[QTreeWidgetItem]:
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def _visible_paths(self) -> list[Path]:
        return [i.data(0, _PATH_ROLE) for i in self._items() if not i.isHidden()]

    def _on_include_subfolders(self, checked: bool) -> None:
        self.include_subfolders_changed.emit(checked)
        self.rescan()

    def _apply_filter(self) -> None:
        needle = self.filter.text().strip().lower()
        for item in self._items():
            item.setHidden(bool(needle) and needle not in item.text(0).lower())
        self._update_summary()

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        self.tree.blockSignals(True)
        for item in self._items():
            if not item.isHidden():
                item.setCheckState(0, state)
        self.tree.blockSignals(False)
        self._update_summary()

    def _checked_or_selected(self) -> list[Path]:
        checked = [
            i.data(0, _PATH_ROLE)
            for i in self._items()
            if i.checkState(0) == Qt.CheckState.Checked and not i.isHidden()
        ]
        return checked or [i.data(0, _PATH_ROLE) for i in self.tree.selectedItems()]

    def _add_checked(self) -> None:
        self._emit_add(self._checked_or_selected())
        self._set_all_checked(False)

    def _emit_add(self, paths: list[Path]) -> None:
        if paths:
            self.add_requested.emit(paths, self._root)

    def _update_summary(self, *_: object) -> None:
        visible = [i for i in self._items() if not i.isHidden()]
        checked = sum(1 for i in visible if i.checkState(0) == Qt.CheckState.Checked)
        self.summary.setText(f"{len(visible)} videos · {checked} checked" if self._root else "")
        self._update_buttons()

    def _update_buttons(self) -> None:
        has_items = self.tree.topLevelItemCount() > 0
        for button in (self.check_all, self.check_none, self.add_checked, self.add_all):
            button.setEnabled(has_items)


def _safe_size(path: Path) -> str:
    try:
        return format_size(path.stat().st_size)
    except OSError:
        return "—"
