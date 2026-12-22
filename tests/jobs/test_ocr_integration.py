"""OCR of image subtitles with the real seconv and Tesseract; skipped when they're missing."""

import re
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from kiln.ffmpeg.executables import FFmpegTools, list_compiled_encoders, locate_ffmpeg
from kiln.ffmpeg.probe import probe_media_file
from kiln.jobs.job import JobContext, JobRequest, JobResult, run_job
from kiln.ocr.tools import OcrTools, locate_ocr_tools
from kiln.settings import EncodeSettings, OutputSettings

INSTALLED_TOOLS = locate_ffmpeg()
INSTALLED_OCR_TOOLS = locate_ocr_tools()
pytestmark = [
    pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed"),
    pytest.mark.skipif(
        INSTALLED_OCR_TOOLS is None or "eng" not in INSTALLED_OCR_TOOLS.languages,
        reason="seconv and Tesseract with English are not installed",
    ),
]
SUBTITLES = """1
00:00:01,000 --> 00:00:03,000
Hello from the subtitles

2
00:00:04,000 --> 00:00:06,000
The quick brown fox jumps
"""
CUE_STARTS = re.compile(r"^(?:(\d\d):)?(\d\d):(\d\d\.\d{3}) -->", re.MULTILINE)


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    assert INSTALLED_TOOLS is not None
    return INSTALLED_TOOLS


@pytest.fixture(scope="module")
def ocr_tools() -> OcrTools:
    assert INSTALLED_OCR_TOOLS is not None
    return INSTALLED_OCR_TOOLS


def _image_subtitles(ocr_tools: OcrTools, folder: Path) -> tuple[Path, Path]:
    """PGS and VobSub versions of SUBTITLES, drawn by seconv."""
    srt = folder / "lines.srt"
    srt.write_text(SUBTITLES, encoding="utf-8")
    for image_format in ("bluraysup", "vobsub"):
        subprocess.run(
            [ocr_tools.seconv_path, str(srt), image_format, f"--output-folder:{folder}"],
            check=True,
            capture_output=True,
        )
    return folder / "lines.sup", folder / "lines.idx"


def _film_with_image_subtitles(tools: FFmpegTools, ocr_tools: OcrTools, folder: Path) -> Path:
    pgs, vobsub = _image_subtitles(ocr_tools, folder)
    film = folder / "film.mkv"
    subprocess.run(
        [
            *(tools.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", "-copyts"),
            *("-f", "lavfi", "-i", "testsrc2=s=320x240:r=24000/1001:d=8"),
            *("-f", "lavfi", "-i", "sine=f=1000:d=8", "-i", str(pgs), "-i", str(vobsub)),
            *("-map", "0", "-map", "1", "-map", "2", "-map", "3"),
            *("-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-c:s", "copy"),
            *("-metadata:s:s", "language=eng", str(film)),
        ],
        check=True,
    )
    return film


def _run(
    tools: FFmpegTools,
    ocr_tools: OcrTools,
    source: Path,
    output: Path,
    encode_settings: EncodeSettings,
) -> JobResult:
    request = JobRequest(
        media_info=probe_media_file(tools.ffprobe_path, source),
        encode_settings=encode_settings,
        output_settings=OutputSettings(
            output_dir=str(output), delete_source=True, use_recycle_bin=False
        ),
        source_root=source.parent,
    )
    context = JobContext(tools, frozenset(), list_compiled_encoders(tools.ffmpeg_path), ocr_tools)
    return run_job(request, context, lambda *_: None, threading.Event())


def _assert_read_text(text: str) -> None:
    assert text.startswith("WEBVTT\n") and text.endswith("\n")
    assert "hello from the subtitles" in text.lower()
    assert "quick brown fox" in text.lower()
    starts = [
        int(hours or 0) * 3600 + int(minutes) * 60 + float(seconds)
        for hours, minutes, seconds in CUE_STARTS.findall(text)
    ]
    assert starts == pytest.approx([1.0, 4.0], abs=0.1)


def _assert_export_has_read_subtitles(export: Path) -> None:
    manifest = (export / "manifest.mpd").read_text(encoding="utf-8")
    for stream_index in (2, 3):
        name = f"subtitle-{stream_index}.eng.vtt"
        assert f"<BaseURL>{name}</BaseURL>" in manifest
        _assert_read_text((export / name).read_text(encoding="utf-8"))


def _subtitle_as_webvtt(tools: FFmpegTools, path: Path, subtitle_number: int) -> str:
    return subprocess.run(
        [
            *(tools.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-i", str(path)),
            *("-map", f"0:s:{subtitle_number}", "-c:s", "webvtt", "-f", "webvtt", "-"),
        ],
        check=True,
        capture_output=True,
        encoding="utf-8",
    ).stdout.replace("\r\n", "\n")


def _ocr_folders() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("kiln-ocr-*"))


def test_pgs_and_vobsub_tracks_become_webvtt_on_the_films_timeline(
    tools: FFmpegTools, ocr_tools: OcrTools, tmp_path: Path
) -> None:
    source_folder = tmp_path / "source"
    source_folder.mkdir()
    film = _film_with_image_subtitles(tools, ocr_tools, source_folder)
    ocr_folders_before = _ocr_folders()

    result = _run(
        tools, ocr_tools, film, tmp_path / "out", EncodeSettings(bflix=True, use_gpu=False)
    )

    assert result.succeeded, result.error
    _assert_export_has_read_subtitles(tmp_path / "out" / "film")
    assert film.exists() and not result.source_deleted
    assert result.source_kept_reason == "subtitles were read with OCR, which can misread text"
    assert _ocr_folders() == ocr_folders_before


PLAIN_SETTINGS = {"video_codec": "copy", "audio_codec": "copy", "use_gpu": False}


def test_a_plain_dash_export_reads_image_subtitles_instead_of_leaving_them_out(
    tools: FFmpegTools, ocr_tools: OcrTools, tmp_path: Path
) -> None:
    film = _film_with_image_subtitles(tools, ocr_tools, tmp_path)
    settings = EncodeSettings(container="dash", **PLAIN_SETTINGS)

    result = _run(tools, ocr_tools, film, tmp_path / "out", settings)

    assert result.succeeded, result.error
    assert not any("image-based" in warning for warning in result.warnings), result.warnings
    _assert_export_has_read_subtitles(tmp_path / "out" / "film_converted")
    assert film.exists() and not result.source_deleted


def test_an_mp4_holds_image_subtitles_as_text_with_their_language(
    tools: FFmpegTools, ocr_tools: OcrTools, tmp_path: Path
) -> None:
    film = _film_with_image_subtitles(tools, ocr_tools, tmp_path)
    settings = EncodeSettings(container="mp4", **PLAIN_SETTINGS)
    ocr_folders_before = _ocr_folders()

    result = _run(tools, ocr_tools, film, tmp_path / "out", settings)

    assert result.succeeded, result.error
    (output,) = result.output_paths
    subtitles = [stream for stream in probe_media_file(tools.ffprobe_path, output).subtitle_streams]
    assert [(s.codec, s.language) for s in subtitles] == [("mov_text", "eng")] * 2
    for subtitle_number in range(2):
        _assert_read_text(_subtitle_as_webvtt(tools, output, subtitle_number))
    assert result.source_kept_reason == "subtitles were read with OCR, which can misread text"
    assert _ocr_folders() == ocr_folders_before
