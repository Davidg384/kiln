"""Small widget helpers shared by the panels."""

from PySide6.QtWidgets import QComboBox, QFrame, QLabel, QVBoxLayout


def create_card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 14)
    layout.setSpacing(8)
    heading = QLabel(title.upper())
    heading.setObjectName("CardTitle")
    layout.addWidget(heading)
    return card, layout


def create_muted_label(text: str = "", object_name: str = "Muted") -> QLabel:
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setWordWrap(True)
    return label


def select_combo_data(combo: QComboBox, value: object) -> bool:
    index = combo.findData(value)
    if index < 0:
        return False
    combo.setCurrentIndex(index)
    return True


class StatTile(QFrame):
    def __init__(self, caption: str) -> None:
        super().__init__()
        self.setObjectName("Card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(2)
        caption_label = QLabel(caption.upper())
        caption_label.setObjectName("StatCaption")
        self._value_label = QLabel("—")
        self._value_label.setObjectName("StatValue")
        self._detail_label = QLabel("")
        self._detail_label.setObjectName("Muted")
        layout.addWidget(caption_label)
        layout.addWidget(self._value_label)
        layout.addWidget(self._detail_label)

    @property
    def value(self) -> str:
        return self._value_label.text()

    def show_value(self, value: str, detail: str = "") -> None:
        self._value_label.setText(value)
        self._detail_label.setText(detail)
