"""Where each file's outputs go."""

import os
from pathlib import Path

from kiln.settings import OutputSettings

SOURCE_COLLISION_SUFFIX = "_converted"


def is_same_path(first: Path, second: Path) -> bool:
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def output_directory(source: Path, source_root: Path | None, settings: OutputSettings) -> Path:
    if not settings.output_dir:
        return source.parent
    custom_directory = Path(settings.output_dir)
    if settings.preserve_structure and source_root is not None:
        try:
            return custom_directory / source.parent.relative_to(source_root)
        except ValueError:
            return custom_directory
    return custom_directory


def conversion_output_path(
    source: Path, source_root: Path | None, settings: OutputSettings, extension: str
) -> Path:
    directory = output_directory(source, source_root, settings)
    path = directory / f"{source.stem}{settings.filename_suffix}{extension}"
    if is_same_path(path, source):
        file_name = f"{source.stem}{settings.filename_suffix}{SOURCE_COLLISION_SUFFIX}{extension}"
        path = directory / file_name
    return path


def _folder_name(name: str) -> str:
    """``name`` without the trailing dots and spaces Windows drops from folder names."""
    return name.rstrip(". ") or "_"


def dash_output_directory(source: Path, source_root: Path | None, settings: OutputSettings) -> Path:
    directory = output_directory(source, source_root, settings)
    return directory / _folder_name(f"{source.stem}{settings.filename_suffix}")


def tracks_directory(source: Path, source_root: Path | None, settings: OutputSettings) -> Path:
    return output_directory(source, source_root, settings) / f"{source.stem} tracks"


def available_output_path(path: Path, overwrite: bool, protected_path: Path | None = None) -> Path:
    """Return ``path``, or a numbered sibling when it exists and may not be replaced."""
    is_protected = protected_path is not None and is_same_path(path, protected_path)
    if not path.exists() or (overwrite and not is_protected):
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1
