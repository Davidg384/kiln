"""Finding Subtitle Edit's seconv and Tesseract, which read image subtitles as text."""

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from kiln.ffmpeg.executables import run_hidden_command

_EXECUTABLE_SUFFIX = ".exe" if sys.platform == "win32" else ""
SECONV_NAME = f"seconv{_EXECUTABLE_SUFFIX}"
TESSERACT_NAME = f"tesseract{_EXECUTABLE_SUFFIX}"
OCR_SUBTITLE_CODECS = frozenset({"dvd_subtitle", "hdmv_pgs_subtitle"})

# Matroska and ffprobe use ISO 639-2/B codes; Tesseract names its data files differently.
_TESSERACT_LANGUAGES = {
    "alb": "sqi",
    "arm": "hye",
    "baq": "eus",
    "bur": "mya",
    "chi": "chi_sim",
    "zho": "chi_sim",
    "cze": "ces",
    "dut": "nld",
    "fre": "fra",
    "geo": "kat",
    "ger": "deu",
    "gre": "ell",
    "ice": "isl",
    "mac": "mkd",
    "may": "msa",
    "per": "fas",
    "rum": "ron",
    "slo": "slk",
    "tib": "bod",
    "wel": "cym",
}
DEFAULT_OCR_LANGUAGE = "eng"


@dataclass(frozen=True)
class OcrTools:
    seconv_path: str
    tesseract_path: str
    languages: frozenset[str] = frozenset()

    def summary(self) -> str:
        languages = ", ".join(sorted(self.languages)) or "no languages"
        return f"seconv with Tesseract ({languages})"


def tesseract_language(language: str) -> str:
    """The Tesseract language for a track's language tag, or English when it has none."""
    language = language.lower()
    if not language or language == "und":
        return DEFAULT_OCR_LANGUAGE
    return _TESSERACT_LANGUAGES.get(language, language)


def _install_directories(*folder_names: str) -> Iterator[Path]:
    roots = (
        os.environ.get("PROGRAMFILES"),
        os.environ.get("PROGRAMFILES(X86)"),
        str(Path(os.environ["LOCALAPPDATA"]) / "Programs")
        if os.environ.get("LOCALAPPDATA")
        else None,
        "C:\\",
    )
    for root in roots:
        if root:
            for folder_name in folder_names:
                yield Path(root) / folder_name


def _find_program(name: str, custom_directory: str, *folder_names: str) -> str | None:
    if custom_directory and (Path(custom_directory) / name).is_file():
        return str(Path(custom_directory) / name)
    if found := shutil.which(name):
        return found
    for directory in _install_directories(*folder_names):
        if (directory / name).is_file():
            return str(directory / name)
    return None


def installed_languages(tesseract_path: str) -> frozenset[str]:
    try:
        result = run_hidden_command([tesseract_path, "--list-langs"])
    except (OSError, subprocess.SubprocessError):
        return frozenset()
    if result.returncode != 0:
        return frozenset()
    # The first line is a heading such as 'List of available languages in "…" (3):'.
    lines = [line.strip() for line in result.stdout.splitlines()[1:]]
    return frozenset(line for line in lines if line and line != "osd")


def locate_ocr_tools(custom_directory: str = "") -> OcrTools | None:
    """Find seconv in ``custom_directory``, on PATH or in the usual folders, and Tesseract.

    Tesseract is looked for beside seconv too. Returns None unless both are found.
    """
    seconv_path = _find_program(SECONV_NAME, custom_directory, "SeConv", "Subtitle Edit")
    if seconv_path is None:
        return None
    tesseract_path = _find_program(TESSERACT_NAME, str(Path(seconv_path).parent), "Tesseract-OCR")
    if tesseract_path is None:
        return None
    return OcrTools(seconv_path, tesseract_path, installed_languages(tesseract_path))
