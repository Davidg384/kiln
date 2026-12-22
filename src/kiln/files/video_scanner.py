"""Finding video files on disk."""

import os
from pathlib import Path

VIDEO_EXTENSIONS = frozenset(
    {
        ".3gp",
        ".asf",
        ".avi",
        ".divx",
        ".f4v",
        ".flv",
        ".m2ts",
        ".m4v",
        ".mkv",
        ".mov",
        ".mp4",
        ".mpeg",
        ".mpg",
        ".mts",
        ".mxf",
        ".ogv",
        ".ts",
        ".vob",
        ".webm",
        ".wmv",
    }
)


STREAMING_MANIFEST_EXTENSION = ".mpd"


def is_video_file(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTENSIONS


def _is_streaming_output_folder(file_names: list[str]) -> bool:
    return any(name.lower().endswith(STREAMING_MANIFEST_EXTENSION) for name in file_names)


def find_video_files(root: Path, recursive: bool) -> list[Path]:
    """Video files under ``root``, skipping DASH output folders full of segment files."""
    found_files: list[Path] = []
    for directory, subdirectory_names, file_names in os.walk(root):
        if _is_streaming_output_folder(file_names):
            subdirectory_names.clear()
            continue
        subdirectory_names.sort(key=str.lower)
        found_files.extend(Path(directory) / name for name in sorted(file_names, key=str.lower))
        if not recursive:
            break
    return [path for path in found_files if is_video_file(path)]
