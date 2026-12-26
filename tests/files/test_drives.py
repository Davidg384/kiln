import os
import stat
import sys
import tempfile
from pathlib import Path

import pytest

from kiln.files.drives import exclude_from_indexing, is_network_path

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Drive types are Windows'")


@windows_only
@pytest.mark.parametrize("path", [r"\\nas\shared\film", "//nas/shared/film"])
def test_unc_paths_are_on_the_network(path: str) -> None:
    assert is_network_path(Path(path))


@windows_only
def test_the_temporary_folder_is_local() -> None:
    assert not is_network_path(Path(tempfile.gettempdir()))


def test_relative_paths_are_local() -> None:
    assert not is_network_path(Path("film"))


@windows_only
def test_files_made_in_an_excluded_folder_are_not_indexed(tmp_path: Path) -> None:
    exclude_from_indexing(tmp_path)
    (tmp_path / "manifest.mpd.tmp").write_text("<MPD/>")
    os.replace(tmp_path / "manifest.mpd.tmp", tmp_path / "manifest.mpd")

    attributes = (tmp_path / "manifest.mpd").stat().st_file_attributes
    assert attributes & stat.FILE_ATTRIBUTE_NOT_CONTENT_INDEXED


def test_excluding_a_missing_folder_does_nothing(tmp_path: Path) -> None:
    exclude_from_indexing(tmp_path / "missing")
