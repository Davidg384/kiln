import subprocess
from pathlib import Path

import pytest

from kiln.ocr import tools
from kiln.ocr.tools import (
    SECONV_NAME,
    TESSERACT_NAME,
    OcrTools,
    installed_languages,
    locate_ocr_tools,
    tesseract_language,
)


@pytest.mark.parametrize(
    ("language", "expected"),
    [("eng", "eng"), ("", "eng"), ("und", "eng"), ("fre", "fra"), ("ger", "deu"), ("jpn", "jpn")],
)
def test_tesseract_language(language: str, expected: str) -> None:
    assert tesseract_language(language) == expected


def test_installed_languages_leave_out_the_heading_and_script_detection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = 'List of available languages in "C:\\tessdata/" (3):\neng\njpn\nosd\n'
    monkeypatch.setattr(
        tools,
        "run_hidden_command",
        lambda args: subprocess.CompletedProcess(args, 0, stdout=output, stderr=""),
    )
    assert installed_languages("tesseract") == frozenset({"eng", "jpn"})


def test_installed_languages_are_none_when_tesseract_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_args: list[str]) -> subprocess.CompletedProcess[str]:
        raise OSError("not a program")

    monkeypatch.setattr(tools, "run_hidden_command", fail)
    assert installed_languages("tesseract") == frozenset()


@pytest.fixture
def no_installed_programs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Program folders in tmp_path, nothing on PATH, and Tesseract knowing English."""
    monkeypatch.setattr(tools.shutil, "which", lambda _name: None)
    monkeypatch.setattr(tools, "installed_languages", lambda _path: frozenset({"eng"}))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "Program Files"))
    for name in ("PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def _program(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_finds_seconv_and_tesseract_in_their_install_folders(no_installed_programs: Path) -> None:
    program_files = no_installed_programs / "Program Files"
    seconv = _program(program_files / "Subtitle Edit" / SECONV_NAME)
    tesseract = _program(program_files / "Tesseract-OCR" / TESSERACT_NAME)

    assert locate_ocr_tools() == OcrTools(str(seconv), str(tesseract), frozenset({"eng"}))


def test_a_chosen_folder_comes_first_and_tesseract_may_sit_beside_seconv(
    no_installed_programs: Path,
) -> None:
    _program(no_installed_programs / "Program Files" / "SeConv" / SECONV_NAME)
    chosen = no_installed_programs / "tools"
    seconv = _program(chosen / SECONV_NAME)
    tesseract = _program(chosen / TESSERACT_NAME)

    found = locate_ocr_tools(str(chosen))
    assert found is not None
    assert (found.seconv_path, found.tesseract_path) == (str(seconv), str(tesseract))


def test_ocr_needs_both_programs(no_installed_programs: Path) -> None:
    _program(no_installed_programs / "Program Files" / "SeConv" / SECONV_NAME)
    assert locate_ocr_tools() is None


def test_summary_lists_the_languages() -> None:
    summary = OcrTools("seconv", "tesseract", frozenset({"jpn", "eng"})).summary()
    assert summary == "seconv with Tesseract (eng, jpn)"
