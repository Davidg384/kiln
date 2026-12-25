"""The OCR job step with FFmpeg and seconv replaced by stand-ins."""

import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.process import FFmpegRunResult
from kiln.jobs import subtitle_ocr
from kiln.jobs.subtitle_ocr import SubtitleOcrError, read_image_subtitles
from kiln.ocr.recognition import SeconvRunResult
from kiln.ocr.tools import OcrTools
from tests.media_factories import make_media_info, subtitle_stream, video_stream

OCR_TOOLS = OcrTools("seconv", "tesseract", frozenset({"eng"}))
PGS = subtitle_stream(2, "hdmv_pgs_subtitle")
VOBSUB = subtitle_stream(3, "dvd_subtitle")
MEDIA_INFO = make_media_info(video_stream(0), PGS, VOBSUB)


class FakePrograms:
    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        ffmpeg: FFmpegRunResult | None = None,
        seconv: SeconvRunResult | None = None,
        output: str = "\ufeffWEBVTT\r\n\r\n00:00:01.000 --> 00:00:02.000\r\nHello",
    ) -> None:
        self.ffmpeg_commands: list[list[str]] = []
        self.seconv_commands: list[list[str]] = []
        self._ffmpeg = ffmpeg or FFmpegRunResult(0, False, "")
        self._seconv = seconv or SeconvRunResult(0, False, "")
        self._output = output
        monkeypatch.setattr(subtitle_ocr, "run_ffmpeg", self._run_ffmpeg)
        monkeypatch.setattr(subtitle_ocr, "run_seconv", self._run_seconv)

    def _run_ffmpeg(self, args: list[str], *_: object) -> FFmpegRunResult:
        self.ffmpeg_commands.append(args)
        return self._ffmpeg

    def _run_seconv(
        self, _tools: object, args: list[str], on_progress: Callable[[float], None], *_: object
    ) -> SeconvRunResult:
        self.seconv_commands.append(args)
        on_progress(1.0)
        if self._seconv.succeeded:
            folder = args[5].removeprefix("--output-folder:")
            name = args[6].removeprefix("--output-filename:")
            (Path(folder) / name).write_bytes(self._output.encode())
        return self._seconv


def _read(tmp_path: Path, progress: list[float] | None = None) -> dict[int, Path] | None:
    return read_image_subtitles(
        FFmpegTools("ffmpeg", "ffprobe"),
        OCR_TOOLS,
        MEDIA_INFO,
        [PGS, VOBSUB],
        tmp_path,
        (progress if progress is not None else []).append,
        threading.Event(),
    )


def test_tracks_are_copied_in_one_pass_then_read_one_by_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    programs = FakePrograms(monkeypatch)
    progress: list[float] = []
    text_files = _read(tmp_path, progress)

    (copy_command,) = programs.ffmpeg_commands
    assert copy_command[-10:] == [
        *("-map", "0:2", "-c", "copy", str(tmp_path / "track-2.mkv")),
        *("-map", "0:3", "-c", "copy", str(tmp_path / "track-3.mkv")),
    ]
    assert [command[1] for command in programs.seconv_commands] == [
        str(tmp_path / "track-2.mkv"),
        str(tmp_path / "track-3.mkv"),
    ]
    assert text_files == {2: tmp_path / "subtitle-2.vtt", 3: tmp_path / "subtitle-3.vtt"}
    assert text_files[2].read_bytes() == b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nHello\n"
    assert progress == sorted(progress) and progress[-1] == 1.0


def test_a_failed_copy_is_an_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    FakePrograms(monkeypatch, ffmpeg=FFmpegRunResult(1, False, "Invalid data\n"))
    with pytest.raises(SubtitleOcrError, match="copy the image subtitles for OCR: Invalid data"):
        _read(tmp_path)


def test_a_track_seconv_cannot_read_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    FakePrograms(monkeypatch, seconv=SeconvRunResult(1, False, "Tesseract not found\n"))
    with pytest.raises(SubtitleOcrError, match="subtitle #2 eng with OCR: Tesseract not found"):
        _read(tmp_path)


def test_a_track_without_subtitle_pictures_gets_no_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    empty = SeconvRunResult(1, False, "Warning: No PGS subtitles in MKV track #1.\n")
    FakePrograms(monkeypatch, seconv=empty)
    assert _read(tmp_path) == {}


def test_output_that_is_not_webvtt_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    FakePrograms(monkeypatch, output="1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    with pytest.raises(SubtitleOcrError, match="is not a WebVTT file"):
        _read(tmp_path)


def test_cancelling_returns_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    FakePrograms(monkeypatch, seconv=SeconvRunResult(1, True, ""))
    assert _read(tmp_path) is None
