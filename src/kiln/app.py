"""Application entry point."""

import sys

from PySide6.QtWidgets import QApplication

from kiln import APP_NAME
from kiln.gui import theme
from kiln.gui.app_icon import create_app_icon, use_own_taskbar_icon
from kiln.gui.main_window import MainWindow
from kiln.settings import load_settings


def main() -> int:
    use_own_taskbar_icon()
    application = QApplication(sys.argv)
    application.setApplicationName(APP_NAME)
    application.setWindowIcon(create_app_icon())
    theme.apply_theme(application)
    window = MainWindow(load_settings())
    window.show()
    return application.exec()


if __name__ == "__main__":
    raise SystemExit(main())
