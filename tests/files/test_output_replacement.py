from pathlib import Path

import pytest

from kiln.files.output_replacement import replace_output_files


def _write_files(folder: Path, contents: dict[str, str]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in contents.items():
        (folder / name).write_text(text, encoding="utf-8")


def _read_files(folder: Path) -> dict[str, str]:
    return {path.name: path.read_text("utf-8") for path in folder.iterdir() if path.is_file()}


def _replace(working_folder: Path, output_folder: Path, previous_names: list[str]) -> None:
    replace_output_files(
        working_folder,
        output_folder,
        [output_folder / name for name in previous_names],
        completion_file=working_folder / "draft",
        completion_name="manifest",
    )


def test_previous_files_are_replaced_and_others_kept(tmp_path: Path) -> None:
    output_folder = tmp_path / "out"
    working_folder = output_folder / "working"
    _write_files(output_folder, {"manifest": "old", "chunk-2": "old", "notes": "mine"})
    _write_files(working_folder, {"draft": "new", "chunk-1": "new"})

    _replace(working_folder, output_folder, ["chunk-2", "manifest"])

    assert _read_files(output_folder) == {"manifest": "new", "chunk-1": "new", "notes": "mine"}
    assert not working_folder.exists()


def test_completion_file_leaves_first_and_arrives_last(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output_folder = tmp_path / "out"
    working_folder = output_folder / "working"
    _write_files(output_folder, {"chunk-2": "old", "manifest": "old"})
    _write_files(working_folder, {"chunk-1": "new", "draft": "new", "chunk-3": "new"})
    moves: list[tuple[str, str]] = []
    original_replace = Path.replace

    def record_replace(origin: Path, destination: Path) -> Path:
        moves.append((origin.relative_to(tmp_path).as_posix(), Path(destination).name))
        return original_replace(origin, destination)

    monkeypatch.setattr(Path, "replace", record_replace)
    _replace(working_folder, output_folder, ["chunk-2", "manifest"])

    assert moves[0] == ("out/manifest", "manifest")
    assert moves[-1] == ("out/working/draft", "manifest")
    assert len(moves) == 5


def test_previous_files_are_put_back_when_a_move_fails(tmp_path: Path) -> None:
    output_folder = tmp_path / "out"
    working_folder = output_folder / "working"
    old_contents = {"manifest": "old", "chunk-2": "old", "same-name": "old"}
    _write_files(output_folder, old_contents)
    _write_files(working_folder, {"draft": "new", "same-name": "new", "blocked": "new"})
    (output_folder / "blocked").mkdir()

    with pytest.raises(OSError):
        _replace(working_folder, output_folder, ["manifest", "chunk-2"])

    assert _read_files(output_folder) == old_contents
    assert not working_folder.exists()
