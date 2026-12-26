"""Telling network folders from local ones, and keeping folders out of Windows Search."""

import ctypes
import sys
from pathlib import Path

_DRIVE_REMOTE = 4
_FILE_ATTRIBUTE_NOT_CONTENT_INDEXED = 0x2000
_INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF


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


def exclude_from_indexing(folder: Path) -> None:
    """Keep Windows Search from reading files made in ``folder``; does nothing elsewhere."""
    if sys.platform != "win32":
        return
    kernel32 = ctypes.windll.kernel32
    attributes = kernel32.GetFileAttributesW(str(folder))
    if attributes == _INVALID_FILE_ATTRIBUTES:
        return
    kernel32.SetFileAttributesW(str(folder), attributes | _FILE_ATTRIBUTE_NOT_CONTENT_INDEXED)
