"""Swapping a folder's previous output files for newly written ones."""

import shutil
from collections.abc import Iterable
from pathlib import Path

_PREVIOUS_FILES_FOLDER_NAME = "previous"


def replace_output_files(
    working_folder: Path,
    output_folder: Path,
    previous_files: Iterable[Path],
    completion_file: Path,
    completion_name: str,
) -> None:
    """Move the files in ``working_folder`` to ``output_folder`` in place of ``previous_files``.

    ``completion_file``, which marks the output as complete, arrives last and is renamed to
    ``completion_name``. A previous file of that name leaves first, so ``output_folder`` never
    looks complete while it holds a mix of old and new files.

    ``working_folder`` is deleted afterwards. If a file can't be moved, the previous files are
    put back and the OSError is raised. Other files in ``output_folder`` are left alone.
    """
    new_files = [
        path for path in working_folder.iterdir() if path.is_file() and path != completion_file
    ]
    completed_output = output_folder / completion_name
    same_name_files = [
        output_folder / path.name
        for path in [*new_files, completed_output]
        if (output_folder / path.name).is_file()
    ]
    outgoing_files = list(dict.fromkeys([*previous_files, *same_name_files]))
    outgoing_files.sort(key=lambda path: path != completed_output)
    previous_folder = working_folder / _PREVIOUS_FILES_FOLDER_NAME
    moves = [(path, previous_folder / path.name) for path in outgoing_files]
    moves += [(path, output_folder / path.name) for path in new_files]
    moves.append((completion_file, completed_output))

    completed_moves: list[tuple[Path, Path]] = []
    try:
        previous_folder.mkdir()
        for origin, destination in moves:
            origin.replace(destination)
            completed_moves.append((origin, destination))
    except OSError:
        _undo_moves(completed_moves, previous_folder)
        shutil.rmtree(working_folder, ignore_errors=True)
        raise
    shutil.rmtree(working_folder, ignore_errors=True)


def _undo_moves(completed_moves: list[tuple[Path, Path]], previous_folder: Path) -> None:
    for origin, destination in reversed(completed_moves):
        try:
            destination.replace(origin)
        except OSError as exc:
            raise OSError(
                f"some previous files could not be put back and are in {previous_folder}: {exc}"
            ) from exc
