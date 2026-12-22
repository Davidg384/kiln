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

from kiln.conversion.track_extraction import EXTRACTABLE_STREAM_KINDS, default_extraction_streams
from kiln.ffmpeg.probe import MediaInfo

_STREAM_INDEX_ROLE = Qt.ItemDataRole.UserRole


def _check_state(checked: bool) -> Qt.CheckState:
    return Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked


class TrackSelectionDialog(QDialog):
    def __init__(
        self,
        media_info: MediaInfo,
        selected_stream_indexes: frozenset[int] | None,
        include_subtitles: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tracks to extract")
        self.setMinimumWidth(480)
        self._default_stream_indexes = frozenset(
            stream.index for stream in default_extraction_streams(media_info, include_subtitles)
        )
        self._has_custom_selection = selected_stream_indexes is not None
        initially_checked = (
            selected_stream_indexes
            if selected_stream_indexes is not None
            else self._default_stream_indexes
        )

        layout = QVBoxLayout(self)
        heading = QLabel(media_info.path.name)
        heading.setObjectName("PanelTitle")
        layout.addWidget(heading)
        hint = QLabel("Checked tracks are saved as separate files, copied without re-encoding.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.track_list = QListWidget()
        for stream in media_info.streams:
            if stream.kind not in EXTRACTABLE_STREAM_KINDS or stream.is_attached_pic:
                continue
            list_item = QListWidgetItem(f"#{stream.index}  {stream.describe()}")
            list_item.setData(_STREAM_INDEX_ROLE, stream.index)
            list_item.setFlags(list_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            list_item.setCheckState(_check_state(stream.index in initially_checked))
            self.track_list.addItem(list_item)
        layout.addWidget(self.track_list)

        quick_select_buttons = QHBoxLayout()
        for label, handler in (
            ("All", lambda: self._check_tracks_where(lambda _: True)),
            ("None", lambda: self._check_tracks_where(lambda _: False)),
            ("Default", self._reset_to_defaults),
        ):
            button = QPushButton(label)
            button.clicked.connect(handler)
            quick_select_buttons.addWidget(button)
        quick_select_buttons.addStretch()
        layout.addLayout(quick_select_buttons)

        dialog_buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        dialog_buttons.accepted.connect(self.accept)
        dialog_buttons.rejected.connect(self.reject)
        layout.addWidget(dialog_buttons)
        self.track_list.itemChanged.connect(self._mark_selection_custom)

    def _list_items(self) -> list[QListWidgetItem]:
        return [self.track_list.item(row) for row in range(self.track_list.count())]

    def _check_tracks_where(self, should_check: Callable[[int], bool]) -> None:
        for list_item in self._list_items():
            stream_index = list_item.data(_STREAM_INDEX_ROLE)
            list_item.setCheckState(_check_state(should_check(stream_index)))

    def _reset_to_defaults(self) -> None:
        self._check_tracks_where(lambda stream_index: stream_index in self._default_stream_indexes)
        self._has_custom_selection = False

    def _mark_selection_custom(self) -> None:
        self._has_custom_selection = True

    def selected_stream_indexes(self) -> frozenset[int] | None:
        """The chosen stream indexes, or None to follow the global defaults."""
        if not self._has_custom_selection:
            return None
        return frozenset(
            list_item.data(_STREAM_INDEX_ROLE)
            for list_item in self._list_items()
            if list_item.checkState() == Qt.CheckState.Checked
        )
