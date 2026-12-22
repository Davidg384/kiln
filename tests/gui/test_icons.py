"""The app icon and the shortcut icons rendered from it."""

from pathlib import Path

import pytest
from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import QApplication

from kiln.gui.app_icon import ICON_PATH, create_app_icon

ICONS = Path(__file__).resolve().parents[2] / "packaging" / "icons"


def _image_sizes(path: Path) -> list[int]:
    reader = QImageReader(str(path))
    sizes = []
    for _ in range(reader.imageCount() or 1):
        image = reader.read()
        assert not image.isNull(), f"{path.name}: {reader.errorString()}"
        sizes.append(image.width())
        if not reader.jumpToNextImage():
            break
    return sizes


def test_the_window_icon_comes_from_the_svg(qt_application: QApplication) -> None:
    assert ICON_PATH.is_file()
    assert not create_app_icon().pixmap(64, 64).isNull()


@pytest.mark.parametrize(
    ("name", "sizes"),
    [
        ("kiln.ico", [16, 20, 24, 32, 40, 48, 64, 128, 256]),
        ("kiln.icns", [16, 32, 64, 128, 256, 512]),
        ("kiln.png", [512]),
    ],
)
def test_shortcut_icons_hold_every_size(
    qt_application: QApplication, name: str, sizes: list[int]
) -> None:
    assert _image_sizes(ICONS / name) == sizes
