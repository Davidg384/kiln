"""Dialog for choosing which tracks of one MKV file are extracted."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from kiln.core.commands import default_extract_streams
from kiln.core.media_info import MediaInfo

_EXTRACTABLE_KINDS = frozenset({"video", "audio", "subtitle"})


class TrackDialog(QDialog):
    def __init__(
        self,
        info: MediaInfo,
        selected: frozenset[int] | None,
        include_subtitles: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tracks to extract")
        self.setMinimumWidth(480)
        self._defaults = frozenset(
            s.index for s in default_extract_streams(info, include_subtitles)
        )
        self._custom = selected is not None
        chosen = selected if selected is not None else self._defaults

        layout = QVBoxLayout(self)
        heading = QLabel(info.path.name)
        heading.setObjectName("PanelTitle")
        layout.addWidget(heading)
        hint = QLabel("Checked tracks are saved as separate files, copied without re-encoding.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.tracks = QListWidget()
        for stream in info.streams:
            if stream.kind not in _EXTRACTABLE_KINDS or stream.is_attached_pic:
                continue
            item = QListWidgetItem(f"#{stream.index}  {stream.describe()}")
            item.setData(Qt.ItemDataRole.UserRole, stream.index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                Qt.CheckState.Checked if stream.index in chosen else Qt.CheckState.Unchecked
            )
            self.tracks.addItem(item)
        layout.addWidget(self.tracks)

        quick = QHBoxLayout()
        for label, handler in (
            ("All", lambda: self._check(lambda _: True)),
            ("None", lambda: self._check(lambda _: False)),
            ("Default", self._reset),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            quick.addWidget(button)
        quick.addStretch()
        layout.addLayout(quick)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.tracks.itemChanged.connect(self._mark_custom)

    def _items(self) -> list[QListWidgetItem]:
        return [self.tracks.item(i) for i in range(self.tracks.count())]

    def _check(self, predicate: Callable[[int], bool]) -> None:
        for item in self._items():
            index = item.data(Qt.ItemDataRole.UserRole)
            item.setCheckState(
                Qt.CheckState.Checked if predicate(index) else Qt.CheckState.Unchecked
            )

    def _reset(self) -> None:
        self._check(lambda index: index in self._defaults)
        self._custom = False

    def _mark_custom(self) -> None:
        self._custom = True

    def selection(self) -> frozenset[int] | None:
        """The chosen stream indexes, or None to follow the global defaults."""
        if not self._custom:
            return None
        return frozenset(
            item.data(Qt.ItemDataRole.UserRole)
            for item in self._items()
            if item.checkState() == Qt.CheckState.Checked
        )
