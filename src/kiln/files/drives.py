"""Telling network folders from local ones."""

import ctypes
import sys
from pathlib import Path

_DRIVE_REMOTE = 4


def is_network_path(path: Path) -> bool:
    """Whether ``path`` is on a network share: a UNC path, or a mapped drive on Windows."""
    if sys.platform != "win32":
        return False
    text = str(path)
    if text.startswith(("\\\\", "//")):
        return True
    drive = path.drive
    if not drive:
        return False
    return ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\") == _DRIVE_REMOTE
