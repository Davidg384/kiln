"""Reading image subtitle tracks as WebVTT with seconv and Tesseract.

Each track is first copied into a file of its own with FFmpeg, so that seconv
sees exactly one track and its cues share the timeline of the other exported
tracks. seconv then reads it with Tesseract in the track's language.
"""

import os
import re
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kiln.conversion.track_extraction import TrackOutput
from kiln.ffmpeg.executables import HIDDEN_WINDOW_FLAGS
from kiln.ffmpeg.probe import StreamInfo
from kiln.ffmpeg.process import kill_when_cancelled
from kiln.ocr.tools import OcrTools, tesseract_language

_OCR_PROGRESS = re.compile(r"OCR\s+(\d+)\s*/\s*(\d+)")
_NO_SUBTITLES = re.compile(r"No \w+ subtitles in")
_OUTPUT_TAIL_LINES = 20
_BYTE_ORDER_MARK = "\ufeff"
# Subtitle Edit's fixes for misread letters, such as "|" for "I"; its other fixes would join
# lines, add full stops and move timings.
OCR_FIX_RULES = (
    "FixCommonOcrErrors",
    "FixUppercaseIInsideWords",
    "FixAloneLowercaseIToUppercaseI",
    "FixMisreadQuotes",
    "FixDoubleApostrophes",
    "FixUnneededSpaces",
    "FixMissingSpaces",
)


@dataclass(frozen=True)
class SeconvRunResult:
    returncode: int
    cancelled: bool
    output: str

    @property
    def succeeded(self) -> bool:
        return self.returncode == 0 and not self.cancelled

    @property
    def found_no_subtitles(self) -> bool:
        """Whether seconv failed because the track holds no subtitle pictures."""
        return not self.succeeded and bool(_NO_SUBTITLES.search(self.output))

    def problem(self) -> str:
        lines = [line.strip(" •│") for line in self.output.splitlines()]
        details = [line for line in lines if line and not line.startswith(("─", "┌", "└", "├"))]
        return details[-1] if details else f"seconv exited with code {self.returncode}"


def track_copy(stream: StreamInfo, folder: Path) -> TrackOutput:
    """Where the image track is copied to on its own, as a Matroska file seconv reads."""
    return TrackOutput(stream, folder / f"track-{stream.index}.mkv", ("-c", "copy"))


def build_seconv_args(
    tools: OcrTools, track_file: Path, language: str, output_path: Path
) -> list[str]:
    args = [
        tools.seconv_path,
        str(track_file),
        "webvtt",
        "--ocr-engine:tesseract",
        f"--ocr-language:{tesseract_language(language)}",
        f"--output-folder:{output_path.parent}",
        f"--output-filename:{output_path.name}",
        "--overwrite",
        f"--fix-common-errors-rules:{','.join(OCR_FIX_RULES)}",
    ]
    if tools.word_list_folder:
        args.append(f"--dictionary-folder:{tools.word_list_folder}")
    return args


def _environment_with_tesseract(tools: OcrTools) -> dict[str, str]:
    environment = dict(os.environ)
    tesseract_folder = str(Path(tools.tesseract_path).parent)
    environment["PATH"] = os.pathsep.join([tesseract_folder, environment.get("PATH", "")])
    return environment


def ocr_progress(line: str) -> float | None:
    """The fraction done that a seconv line such as ``OCR 12/400 (3%)...`` reports."""
    if match := _OCR_PROGRESS.search(line):
        done, total = int(match[1]), int(match[2])
        return min(1.0, done / total) if total else None
    return None


def run_seconv(
    tools: OcrTools,
    args: list[str],
    on_progress: Callable[[float], None],
    cancel_event: threading.Event,
) -> SeconvRunResult:
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_environment_with_tesseract(tools),
        creationflags=HIDDEN_WINDOW_FLAGS,
    )
    threading.Thread(target=kill_when_cancelled, args=(process, cancel_event), daemon=True).start()
    output_tail: deque[str] = deque(maxlen=_OUTPUT_TAIL_LINES)
    assert process.stdout is not None
    for line in process.stdout:
        output_tail.append(line)
        if (fraction := ocr_progress(line)) is not None:
            on_progress(fraction)
    returncode = process.wait()
    cancelled = returncode != 0 and cancel_event.is_set()
    return SeconvRunResult(returncode, cancelled, "".join(output_tail))


def tidy_webvtt(path: Path) -> None:
    """Drop seconv's byte order mark and end the file with a newline, like FFmpeg's files."""
    text = path.read_text(encoding="utf-8").removeprefix(_BYTE_ORDER_MARK)
    if not text.startswith("WEBVTT"):
        raise ValueError(f"{path.name} is not a WebVTT file")
    path.write_text(text.rstrip() + "\n", encoding="utf-8", newline="\n")
