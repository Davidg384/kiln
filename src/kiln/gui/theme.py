"""Dark theme: palette colours and the application style sheet."""

from pathlib import Path

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

CHECK_ICON_PATH = (Path(__file__).parent / "assets" / "check.svg").as_posix()

BACKGROUND = "#0f1116"
SURFACE = "#161922"
CARD = "#1c202b"
CARD_HOVER = "#232836"
BORDER = "#2a3040"
TEXT = "#e7e9f0"
MUTED = "#8c94a8"
ACCENT = "#6d8bff"
ACCENT_HOVER = "#8199ff"
SUCCESS = "#4cc38a"
WARNING = "#f0b44c"
DANGER = "#f06c6c"

STYLE_SHEET = f"""
* {{
    color: {TEXT};
    font-size: 10pt;
}}
QMainWindow, QDialog {{
    background: {BACKGROUND};
}}
QWidget#Panel {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QLabel {{
    background: transparent;
}}
QLabel#PanelTitle {{
    font-size: 13pt;
    font-weight: 600;
}}
QLabel#CardTitle {{
    font-size: 9pt;
    font-weight: 700;
    color: {MUTED};
    letter-spacing: 1px;
}}
QLabel#Muted {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#Warning {{
    color: {WARNING};
    font-size: 9pt;
}}
QLabel#StatValue {{
    font-size: 15pt;
    font-weight: 600;
}}
QLabel#StatCaption {{
    color: {MUTED};
    font-size: 8.5pt;
}}
QLabel#Badge {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 11px;
    padding: 3px 12px;
    color: {MUTED};
}}
QLabel#Badge[active="true"] {{
    color: {SUCCESS};
    border-color: {SUCCESS};
}}
QPushButton {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px 14px;
}}
QPushButton:hover {{
    background: {CARD_HOVER};
    border-color: {ACCENT};
}}
QPushButton:pressed {{
    background: {BORDER};
}}
QPushButton:disabled {{
    color: #545b6d;
    border-color: {BORDER};
    background: {SURFACE};
}}
QPushButton#Primary {{
    background: {ACCENT};
    border: none;
    color: white;
    font-weight: 600;
    padding: 9px 22px;
}}
QPushButton#Primary:hover {{
    background: {ACCENT_HOVER};
}}
QPushButton#Primary:disabled {{
    background: #34406b;
    color: #9aa3c4;
}}
QPushButton#Danger:hover {{
    border-color: {DANGER};
    color: {DANGER};
}}
QComboBox, QLineEdit, QSpinBox {{
    background: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 5px 9px;
    selection-background-color: {ACCENT};
}}
QComboBox:hover, QLineEdit:hover, QLineEdit:focus, QComboBox:focus {{
    border-color: {ACCENT};
}}
QComboBox:disabled, QLineEdit:disabled {{
    color: #545b6d;
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background: {CARD};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT};
    outline: none;
}}
QCheckBox, QRadioButton {{
    spacing: 8px;
    background: transparent;
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: #545b6d;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    border: 1px solid {BORDER};
    background: {SURFACE};
}}
QCheckBox::indicator {{
    border-radius: 4px;
}}
QCheckBox::indicator:checked, QTreeWidget::indicator:checked, QListWidget::indicator:checked {{
    image: url({CHECK_ICON_PATH});
}}
QTreeWidget::indicator, QListWidget::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid #3a4256;
    border-radius: 4px;
    background: {SURFACE};
}}
QTreeWidget::indicator:checked, QListWidget::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
}}
QSlider::groove:horizontal {{
    height: 6px;
    background: {BORDER};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ACCENT};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal:disabled {{
    background: #3a4152;
}}
QSlider::handle:horizontal {{
    background: white;
    width: 16px;
    height: 16px;
    margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:disabled {{
    background: #6b7285;
}}
QTableView, QTreeWidget, QListWidget, QPlainTextEdit {{
    background: {SURFACE};
    alternate-background-color: #191d27;
    border: 1px solid {BORDER};
    border-radius: 8px;
    gridline-color: transparent;
    selection-background-color: #2d3a66;
    selection-color: {TEXT};
    outline: none;
}}
QTableView::item, QTreeWidget::item, QListWidget::item {{
    padding: 4px;
    border: none;
}}
QTreeWidget::item:selected {{
    background: #2d3a66;
}}
QHeaderView::section {{
    background: {CARD};
    color: {MUTED};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 8px;
    font-weight: 600;
    font-size: 9pt;
}}
QTableCornerButton::section {{
    background: {CARD};
    border: none;
}}
QProgressBar {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 7px;
    height: 14px;
    text-align: center;
    font-size: 8.5pt;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 6px;
}}
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: {BORDER};
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: #3a4256;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER};
    border-radius: 4px;
    min-width: 30px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
}}
QSplitter::handle {{
    background: transparent;
}}
QMenuBar {{
    background: {BACKGROUND};
}}
QMenuBar::item:selected, QMenu::item:selected {{
    background: {CARD_HOVER};
}}
QMenu {{
    background: {CARD};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
}}
QToolTip {{
    background: {CARD};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 6px;
}}
"""


def apply_theme(application: QApplication) -> None:
    application.setStyle("Fusion")
    application.setFont(QFont("Segoe UI", 10))
    palette = QPalette()
    palette_colors = {
        QPalette.ColorRole.Window: BACKGROUND,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: SURFACE,
        QPalette.ColorRole.AlternateBase: CARD,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: CARD,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: CARD,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.PlaceholderText: MUTED,
    }
    for role, color in palette_colors.items():
        palette.setColor(role, QColor(color))
    application.setPalette(palette)
    application.setStyleSheet(STYLE_SHEET)
