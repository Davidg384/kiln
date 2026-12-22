from pathlib import Path

import pytest

from kiln.files.output_replacement import replace_output_files


def _write_files(folder: Path, contents: dict[str, str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in contents.items():
        (folder / name).write_text(text, encoding="utf-8")


def _read_files(folder: Path) -> dict[str, str]:
    return {path.name: path.read_text("utf-8") for path in folder.iterdir() if path.is_file()}


def test_previous_files_are_replaced_and_others_kept(tmp_path: Path) -> None:
    output_folder = tmp_path / "out"
    working_folder = output_folder / "working"
    _write_files(output_folder, {"manifest": "old", "chunk-2": "old", "notes": "mine"})
    _write_files(working_folder, {"manifest": "new", "chunk-1": "new"})

    previous_files = [output_folder / "manifest", output_folder / "chunk-2"]
    replace_output_files(working_folder, output_folder, previous_files)

    assert _read_files(output_folder) == {"manifest": "new", "chunk-1": "new", "notes": "mine"}
    assert not working_folder.exists()


def test_previous_files_are_put_back_when_a_move_fails(tmp_path: Path) -> None:
    output_folder = tmp_path / "out"
    working_folder = output_folder / "working"
    old_contents = {"manifest": "old", "chunk-2": "old", "same-name": "old"}
    _write_files(output_folder, old_contents)
    _write_files(working_folder, {"manifest": "new", "same-name": "new", "blocked": "new"})
    (output_folder / "blocked").mkdir()

    previous_files = [output_folder / "manifest", output_folder / "chunk-2"]
    with pytest.raises(OSError):
        replace_output_files(working_folder, output_folder, previous_files)

    assert _read_files(output_folder) == old_contents
    assert not working_folder.exists()
