import os

# Must be set before the QApplication exists, so that no display is needed.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest
from PySide6.QtWidgets import QApplication

from kiln.gui import theme


@pytest.fixture(scope="session")
def qt_application() -> QApplication:
    application = QApplication([])
    theme.apply_theme(application)
    return application
