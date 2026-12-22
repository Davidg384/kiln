import sys
import tempfile
from pathlib import Path

import pytest

from kiln.files.drives import is_network_path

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
