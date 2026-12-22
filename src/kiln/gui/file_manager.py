"""Showing files and folders in the system file manager."""

import ctypes
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices


def _select_in_explorer(path: Path) -> bool:
    """Open Explorer on the folder holding ``path`` with it selected; False if that failed."""
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.ILCreateFromPathW.argtypes = [wintypes.LPCWSTR]
    shell32.SHOpenFolderAndSelectItems.argtypes = [
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    ctypes.windll.ole32.CoInitialize(None)
    item = shell32.ILCreateFromPathW(str(path))
    if not item:
        return False
    try:
        return shell32.SHOpenFolderAndSelectItems(item, 0, None, 0) == 0
    finally:
        shell32.ILFree(item)


def reveal_in_file_manager(path: Path, select: bool = True) -> None:
    """Open the folder holding ``path`` with it selected, or open ``path`` itself."""
    if select and sys.platform == "win32" and _select_in_explorer(path):
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent if select else path)))
