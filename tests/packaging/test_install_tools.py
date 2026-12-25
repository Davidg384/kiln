"""The installer's helper for FFmpeg, Tesseract and seconv, without installing anything."""

import base64
import importlib.util
import re
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "packaging" / "install_tools.py"
_SPEC = importlib.util.spec_from_file_location("install_tools", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
install_tools = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(install_tools)


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Windows", "AMD64", "SeConv-Windows-x64.zip"),
        ("Linux", "x86_64", "SeConv-Linux-x64.tar.gz"),
        ("Linux", "aarch64", "SeConv-Linux-ARM64.tar.gz"),
        ("Darwin", "arm64", "SeConv-macOS-ARM64.zip"),
        ("FreeBSD", "amd64", None),
        ("Linux", "riscv64", None),
    ],
)
def test_seconv_download_for_each_computer(system: str, machine: str, expected: str) -> None:
    assert install_tools.seconv_asset_name(system, machine) == expected


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("", []), ("n", []), ("No", []), ("jpn", ["jpn"]), ("fre, ger spa", ["fra", "deu", "spa"])],
)
def test_languages_typed_become_tesseract_codes(answer: str, expected: list[str]) -> None:
    assert install_tools.tesseract_languages_from(answer) == expected


def test_elevated_copy_passes_paths_with_quotes_and_brackets_intact() -> None:
    source = Path("C:/Users/o'brien/jpn.traineddata")
    destination = Path("C:/Program Files (x86)/Tesseract-OCR/tessdata/jpn.traineddata")
    command = install_tools.elevated_copy_command(source, destination)

    assert "-Verb RunAs" in command
    (encoded,) = re.findall(r"-EncodedCommand (\S+)'", command)
    copy = base64.b64decode(encoded).decode("utf-16-le")
    assert copy == (
        f"Copy-Item -LiteralPath '{str(source).replace(chr(39), chr(39) * 2)}' "
        f"-Destination '{destination}'"
    )


def test_apt_refreshes_its_package_lists_before_installing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    class Finished:
        returncode = 0

    monkeypatch.setattr(
        install_tools.subprocess, "run", lambda command: commands.append(command) or Finished()
    )
    monkeypatch.setattr(install_tools, "_as_root", lambda command: ["sudo", *command])
    apt = next(pm for pm in install_tools.PACKAGE_MANAGERS if pm.name == "apt-get")

    assert install_tools.install_packages(apt, apt.tesseract)
    assert commands == [
        ["sudo", "apt-get", "update"],
        ["sudo", "apt-get", "install", "-y", "tesseract-ocr"],
    ]


def test_winget_installs_one_package_per_command_without_sudo(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    commands: list[list[str]] = []

    class Finished:
        returncode = 0

    monkeypatch.setattr(
        install_tools.subprocess, "run", lambda command: commands.append(command) or Finished()
    )
    winget = install_tools.PACKAGE_MANAGERS[0]

    assert install_tools.install_packages(winget, ("A.One", "B.Two"))
    assert [command[0] for command in commands] == ["winget", "winget"]
    assert [command[-1] for command in commands] == ["A.One", "B.Two"]


def test_word_lists_for_each_language() -> None:
    assert install_tools.word_list_names("eng") == [
        "eng_OCRFixReplaceList.xml",
        "en_US.aff",
        "en_US.dic",
    ]
    assert install_tools.word_list_names("fra") == ["fra_OCRFixReplaceList.xml"]


def test_word_lists_skip_languages_subtitle_edit_has_none_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    downloaded: list[str] = []

    def download(url: str, destination: Path) -> None:
        if "jpn" in url:
            raise install_tools.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        downloaded.append(destination.name)
        destination.write_text("<list/>", encoding="utf-8")

    monkeypatch.setattr(install_tools, "_download", download)
    monkeypatch.setattr(install_tools, "user_word_list_directory", lambda: tmp_path / "lists")
    install_tools.install_word_lists(["eng", "jpn"])

    assert sorted(downloaded) == sorted(["names.xml", *install_tools.word_list_names("eng")])
    assert sorted(path.name for path in (tmp_path / "lists").iterdir()) == sorted(downloaded)
    assert install_tools.missing_word_lists(["eng"], tmp_path / "lists") == []
