"""Locating the FFmpeg binaries and running short helper commands."""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
_EXE = ".exe" if sys.platform == "win32" else ""


@dataclass(frozen=True)
class FFmpegTools:
    ffmpeg: str
    ffprobe: str


def tools_in_directory(directory: Path) -> FFmpegTools | None:
    ffmpeg = directory / f"ffmpeg{_EXE}"
    ffprobe = directory / f"ffprobe{_EXE}"
    if ffmpeg.is_file() and ffprobe.is_file():
        return FFmpegTools(str(ffmpeg), str(ffprobe))
    return None


def _candidate_dirs() -> Iterator[Path]:
    local = os.environ.get("LOCALAPPDATA")
    if local:
        packages = Path(local) / "Microsoft" / "WinGet" / "Packages"
        if packages.is_dir():
            yield from sorted(packages.glob("*FFmpeg*/*/bin"), reverse=True)
    for root in (os.environ.get("PROGRAMFILES"), "C:\\"):
        if root:
            yield Path(root) / "ffmpeg" / "bin"


def locate_ffmpeg(custom_dir: str = "") -> FFmpegTools | None:
    """Find FFmpeg in ``custom_dir``, on PATH, or in the usual Windows install folders."""
    if custom_dir and (tools := tools_in_directory(Path(custom_dir))):
        return tools
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if ffmpeg and ffprobe:
        return FFmpegTools(ffmpeg, ffprobe)
    for directory in _candidate_dirs():
        if tools := tools_in_directory(directory):
            return tools
    return None


def run_quiet(args: list[str], timeout: float = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=NO_WINDOW,
        stdin=subprocess.DEVNULL,
    )


def available_encoders(ffmpeg: str) -> frozenset[str]:
    try:
        result = run_quiet([ffmpeg, "-hide_banner", "-encoders"])
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    names = set()
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] in "VAS":
            names.add(parts[1])
    return frozenset(names)
