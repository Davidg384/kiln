"""Where each file's outputs go."""

import os
from pathlib import Path

from kiln.core.settings import OutputSettings

FALLBACK_SUFFIX = "_converted"


def same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def output_directory(source: Path, source_root: Path | None, settings: OutputSettings) -> Path:
    if not settings.output_dir:
        return source.parent
    base = Path(settings.output_dir)
    if settings.preserve_structure and source_root is not None:
        try:
            return base / source.parent.relative_to(source_root)
        except ValueError:
            return base
    return base


def conversion_output_path(
    source: Path, source_root: Path | None, settings: OutputSettings, extension: str
) -> Path:
    directory = output_directory(source, source_root, settings)
    path = directory / f"{source.stem}{settings.filename_suffix}{extension}"
    if same_path(path, source):
        path = directory / f"{source.stem}{settings.filename_suffix}{FALLBACK_SUFFIX}{extension}"
    return path


def tracks_directory(source: Path, source_root: Path | None, settings: OutputSettings) -> Path:
    return output_directory(source, source_root, settings) / f"{source.stem} tracks"


def available_path(path: Path, overwrite: bool, protected: Path | None = None) -> Path:
    """Return ``path``, or a numbered sibling when it exists and may not be replaced."""
    if not path.exists() or (overwrite and not (protected and same_path(path, protected))):
        return path
    counter = 1
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1
