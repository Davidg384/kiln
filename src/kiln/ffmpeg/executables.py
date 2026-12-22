"""Locating the FFmpeg binaries and running short helper commands."""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

HIDDEN_WINDOW_FLAGS = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_EXECUTABLE_SUFFIX = ".exe" if sys.platform == "win32" else ""


@dataclass(frozen=True)
class FFmpegTools:
    ffmpeg_path: str
    ffprobe_path: str


def find_tools_in_directory(directory: Path) -> FFmpegTools | None:
    ffmpeg_path = directory / f"ffmpeg{_EXECUTABLE_SUFFIX}"
    ffprobe_path = directory / f"ffprobe{_EXECUTABLE_SUFFIX}"
    if ffmpeg_path.is_file() and ffprobe_path.is_file():
        return FFmpegTools(str(ffmpeg_path), str(ffprobe_path))
    return None


def _common_install_directories() -> Iterator[Path]:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        winget_packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if winget_packages.is_dir():
            yield from sorted(winget_packages.glob("*FFmpeg*/*/bin"), reverse=True)
    for install_root in (os.environ.get("PROGRAMFILES"), "C:\\"):
        if install_root:
            yield Path(install_root) / "ffmpeg" / "bin"


def locate_ffmpeg(custom_directory: str = "") -> FFmpegTools | None:
    """Find FFmpeg in ``custom_directory``, on PATH, or in the usual Windows install folders."""
    if custom_directory and (tools := find_tools_in_directory(Path(custom_directory))):
        return tools
    ffmpeg_path, ffprobe_path = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg_path and ffprobe_path:
        return FFmpegTools(ffmpeg_path, ffprobe_path)
    for directory in _common_install_directories():
        if tools := find_tools_in_directory(directory):
            return tools
    return None


def run_hidden_command(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=HIDDEN_WINDOW_FLAGS,
        stdin=subprocess.DEVNULL,
    )


def list_compiled_encoders(ffmpeg_path: str) -> frozenset[str]:
    try:
        result = run_hidden_command([ffmpeg_path, "-hide_banner", "-encoders"])
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    encoder_names = set()
    for line in result.stdout.splitlines():
        columns = line.split()
        if len(columns) < 2:
            continue
        capability_flags, encoder_name = columns[0], columns[1]
        if len(capability_flags) == 6 and capability_flags[0] in "VAS":
            encoder_names.add(encoder_name)
    return frozenset(encoder_names)
