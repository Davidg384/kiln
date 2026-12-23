from pathlib import Path

from kiln.files.output_paths import (
    available_output_path,
    conversion_output_path,
    dash_output_directory,
    output_directory,
    tracks_directory,
)
from kiln.settings import OutputSettings


def test_output_next_to_source(tmp_path: Path) -> None:
    source = tmp_path / "a" / "clip.mp4"
    path = conversion_output_path(source, tmp_path, OutputSettings(), ".mkv")
    assert path == tmp_path / "a" / "clip_converted.mkv"


def test_custom_folder_recreates_structure(tmp_path: Path) -> None:
    source = tmp_path / "in" / "season 1" / "ep.mkv"
    nested = OutputSettings(output_dir=str(tmp_path / "out"))
    assert output_directory(source, tmp_path / "in", nested) == tmp_path / "out" / "season 1"
    flat = OutputSettings(output_dir=str(tmp_path / "out"), preserve_structure=False)
    assert output_directory(source, tmp_path / "in", flat) == tmp_path / "out"
    assert output_directory(source, None, nested) == tmp_path / "out"


def test_output_never_targets_the_source(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    path = conversion_output_path(source, None, OutputSettings(filename_suffix=""), ".mp4")
    assert path == tmp_path / "clip_converted.mp4"


def test_tracks_folder(tmp_path: Path) -> None:
    source = tmp_path / "movie.mkv"
    assert tracks_directory(source, None, OutputSettings()) == tmp_path / "movie tracks"


def test_dash_folder_drops_trailing_dots_and_spaces(tmp_path: Path) -> None:
    source = tmp_path / "09 - My Precious....mkv"
    settings = OutputSettings(filename_suffix="")
    assert dash_output_directory(source, None, settings) == tmp_path / "09 - My Precious"
    assert dash_output_directory(tmp_path / "... .mkv", None, settings) == tmp_path / "_"


def test_available_output_path_numbers_existing_files(tmp_path: Path) -> None:
    target = tmp_path / "out.mp4"
    assert available_output_path(target, overwrite=False) == target
    target.touch()
    assert available_output_path(target, overwrite=False) == tmp_path / "out (1).mp4"
    (tmp_path / "out (1).mp4").touch()
    assert available_output_path(target, overwrite=False) == tmp_path / "out (2).mp4"
    assert available_output_path(target, overwrite=True) == target


def test_overwrite_never_replaces_protected_source(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    source.touch()
    resolved = available_output_path(source, overwrite=True, protected_path=source)
    assert resolved == tmp_path / "clip (1).mp4"
