from pathlib import Path

from kiln.ocr.recognition import (
    SeconvRunResult,
    build_seconv_args,
    ocr_progress,
    tidy_webvtt,
    track_copy,
)
from kiln.ocr.tools import OcrTools
from tests.media_factories import subtitle_stream

OCR_TOOLS = OcrTools("C:/SeConv/seconv.exe", "C:/Tesseract-OCR/tesseract.exe", frozenset({"fra"}))


def test_seconv_reads_one_track_in_its_language_into_the_named_file() -> None:
    output = Path("C:/temp/kiln-ocr/subtitle-3.vtt")
    args = build_seconv_args(OCR_TOOLS, Path("C:/temp/kiln-ocr/track-3.mkv"), "fre", output)

    assert args == [
        "C:/SeConv/seconv.exe",
        str(Path("C:/temp/kiln-ocr/track-3.mkv")),
        "webvtt",
        "--ocr-engine:tesseract",
        "--ocr-language:fra",
        f"--output-folder:{output.parent}",
        "--output-filename:subtitle-3.vtt",
        "--overwrite",
    ]


def test_each_image_track_is_copied_into_a_matroska_file_of_its_own() -> None:
    copy = track_copy(subtitle_stream(3, "dvd_subtitle"), Path("C:/temp"))
    assert copy.path == Path("C:/temp/track-3.mkv")
    assert copy.codec_args == ("-c", "copy")


def test_ocr_progress() -> None:
    assert ocr_progress("OCR 12/400 (3%)...") == 0.03
    assert ocr_progress("OCR 0/0") is None
    assert ocr_progress("Loading track #1") is None


def test_problem_is_the_last_line_with_a_message() -> None:
    output = "┌────┐\n│ • Language 'jpn' not found │\n└────┘\n"
    assert SeconvRunResult(1, False, output).problem() == "Language 'jpn' not found"
    assert SeconvRunResult(2, False, "").problem() == "seconv exited with code 2"


def test_tidy_webvtt_drops_the_byte_order_mark_and_ends_with_a_newline(tmp_path: Path) -> None:
    path = tmp_path / "subtitle.vtt"
    path.write_bytes("\ufeffWEBVTT\r\n\r\n00:00:01.000 --> 00:00:02.000\r\nHello".encode())
    tidy_webvtt(path)
    assert path.read_bytes() == b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n"
