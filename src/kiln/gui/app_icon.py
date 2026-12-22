"""The application's icon, from the logo's SVG."""

import ctypes
import sys
from pathlib import Path

from PySide6.QtGui import QIcon

ICON_PATH = Path(__file__).parent / "assets" / "kiln.svg"
_WINDOWS_APP_ID = "Kiln.VideoConverter"


def create_app_icon() -> QIcon:
    return QIcon(str(ICON_PATH))


def use_own_taskbar_icon() -> None:
    """Make Windows group Kiln under its own icon rather than Python's."""
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(_WINDOWS_APP_ID)
