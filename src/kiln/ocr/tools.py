"""Finding Subtitle Edit's seconv and Tesseract, which read image subtitles as text."""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from kiln.ffmpeg.executables import run_hidden_command
from kiln.ffmpeg.probe import StreamInfo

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
    word_list_folder: str | None = None

    def summary(self) -> str:
        languages = ", ".join(sorted(self.languages)) or "no languages"
        return f"seconv with Tesseract ({languages})"


def tesseract_language(language: str) -> str:
    """The Tesseract language for a track's language tag, or English when it has none."""
    language = language.lower()
    if not language or language == "und":
        return DEFAULT_OCR_LANGUAGE
    return _TESSERACT_LANGUAGES.get(language, language)


def can_read_with_ocr(stream: StreamInfo, ocr_languages: frozenset[str] | None) -> bool:
    """Whether OCR can read ``stream``; ``ocr_languages`` is None when OCR isn't set up."""
    return (
        ocr_languages is not None
        and stream.codec in OCR_SUBTITLE_CODECS
        and tesseract_language(stream.language) in ocr_languages
    )


def missing_ocr_languages(
    streams: list[StreamInfo], ocr_languages: frozenset[str] | None
) -> list[str]:
    """The Tesseract languages that would let OCR read the image subtitles it can't yet."""
    if ocr_languages is None:
        return []
    return sorted(
        {
            tesseract_language(stream.language)
            for stream in streams
            if stream.codec in OCR_SUBTITLE_CODECS
        }
        - ocr_languages
    )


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


def user_seconv_directory() -> Path:
    """Where Kiln's installer puts seconv, which needs no administrator rights."""
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        return Path(local_app_data) / "Programs" / "SeConv"
    return Path.home() / ".local" / "share" / "kiln" / "SeConv"


def user_word_list_directory() -> Path:
    """Where Kiln's installer puts Subtitle Edit's lists of common OCR mistakes."""
    if local_app_data := os.environ.get("LOCALAPPDATA"):
        return Path(local_app_data) / "Kiln" / "OcrWordLists"
    return Path.home() / ".local" / "share" / "kiln" / "OcrWordLists"


def _find_program(name: str, custom_directory: str, *folder_names: str) -> str | None:
    if custom_directory and (Path(custom_directory) / name).is_file():
        return str(Path(custom_directory) / name)
    if found := shutil.which(name):
        return found
    for directory in _install_directories(*folder_names):
        if (directory / name).is_file():
            return str(directory / name)
    return None


def _list_languages(tesseract_path: str) -> list[str]:
    """Tesseract's language listing: a heading naming its data folder, then one per line."""
    try:
        result = run_hidden_command([tesseract_path, "--list-langs"])
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def installed_languages(tesseract_path: str) -> frozenset[str]:
    return frozenset(line for line in _list_languages(tesseract_path)[1:] if line != "osd")


def tessdata_directory(tesseract_path: str) -> Path | None:
    """The folder Tesseract reads language data from, named in its listing's heading:
    'List of available languages in "/usr/share/tessdata/" (2):'.
    """
    lines = _list_languages(tesseract_path)
    if lines and (match := re.search(r'"(.+)"', lines[0])):
        return Path(match[1])
    return None


def find_seconv(custom_directory: str = "") -> str | None:
    """seconv in ``custom_directory``, on PATH, in the usual folders or where Kiln installs it."""
    return _find_program(SECONV_NAME, custom_directory, "SeConv", "Subtitle Edit") or _find_program(
        SECONV_NAME, str(user_seconv_directory())
    )


def find_tesseract(seconv_path: str | None = None) -> str | None:
    """Tesseract beside seconv, on PATH or in the usual folders."""
    beside_seconv = str(Path(seconv_path).parent) if seconv_path else ""
    return _find_program(TESSERACT_NAME, beside_seconv, "Tesseract-OCR")


def locate_ocr_tools(custom_directory: str = "") -> OcrTools | None:
    """Find seconv and Tesseract; None unless both are found."""
    seconv_path = find_seconv(custom_directory)
    if seconv_path is None:
        return None
    tesseract_path = find_tesseract(seconv_path)
    if tesseract_path is None:
        return None
    word_lists = user_word_list_directory()
    return OcrTools(
        seconv_path,
        tesseract_path,
        installed_languages(tesseract_path),
        str(word_lists) if word_lists.is_dir() else None,
    )
