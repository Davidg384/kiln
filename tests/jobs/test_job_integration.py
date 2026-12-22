"""End-to-end jobs against a real FFmpeg; skipped when FFmpeg is not installed."""

import subprocess
import threading
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from kiln.ffmpeg.executables import FFmpegTools, list_compiled_encoders, locate_ffmpeg
from kiln.ffmpeg.probe import probe_media_file
from kiln.jobs.job import JobContext, JobRequest, JobResult, estimate_job, run_job
from kiln.settings import EncodeSettings, OutputSettings

INSTALLED_TOOLS = locate_ffmpeg()
pytestmark = pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed")


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    assert INSTALLED_TOOLS is not None
    return INSTALLED_TOOLS


@pytest.fixture
def sample_mkv(tmp_path: Path, tools: FFmpegTools) -> Path:
    path = tmp_path / "in" / "sample.mkv"
    path.parent.mkdir()
    subprocess.run(
        [
            tools.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x240:r=25:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=d=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
    )
    return path


def _job_context(tools: FFmpegTools) -> JobContext:
    return JobContext(tools, frozenset(), list_compiled_encoders(tools.ffmpeg_path))


def _run_recording_progress(
    request: JobRequest, tools: FFmpegTools
) -> tuple[list[float], JobResult]:
    progress_fractions: list[float] = []
    result = run_job(
        request,
        _job_context(tools),
        lambda fraction, _: progress_fractions.append(fraction),
        threading.Event(),
    )
    return progress_fractions, result


def test_extract_convert_and_delete_source(
    tmp_path: Path, tools: FFmpegTools, sample_mkv: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, sample_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(container="webm", video_codec="vp9", speed=0, use_gpu=False),
        output_settings=OutputSettings(
            output_dir=str(tmp_path / "out"),
            extract_mkv_tracks=True,
            delete_source=True,
            use_recycle_bin=False,
        ),
        source_root=sample_mkv.parent,
    )
    assert estimate_job(request, _job_context(tools)).size

    progress_fractions, result = _run_recording_progress(request, tools)
    assert result.succeeded, result.error
    output_names = sorted(path.name for path in result.output_paths)
    assert output_names == ["sample.00.video.mp4", "sample.01.audio.m4a", "sample_converted.webm"]
    assert all(path.is_file() and path.stat().st_size > 0 for path in result.output_paths)
    assert progress_fractions[-1] == 1.0
    assert result.source_deleted and not sample_mkv.exists()
    converted = probe_media_file(tools.ffprobe_path, tmp_path / "out" / "sample_converted.webm")
    assert converted.video_stream is not None and converted.video_stream.codec == "vp9"
    assert [audio.codec for audio in converted.audio_streams] == ["opus"]


def test_failed_job_removes_partial_output_and_keeps_source(
    tmp_path: Path, tools: FFmpegTools, sample_mkv: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, sample_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(container="mp4", video_codec="h264", resolution="480"),
        output_settings=OutputSettings(delete_source=True, use_recycle_bin=False),
    )
    sample_mkv.write_bytes(b"not a video any more")
    _, result = _run_recording_progress(request, tools)
    assert not result.succeeded and result.error
    assert sample_mkv.exists()
    assert not (sample_mkv.parent / "sample_converted.mp4").exists()


def test_cancel_stops_the_job(tmp_path: Path, tools: FFmpegTools, sample_mkv: Path) -> None:
    media_info = probe_media_file(tools.ffprobe_path, sample_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(container="mkv", video_codec="h264"),
        output_settings=OutputSettings(),
    )
    cancel_event = threading.Event()
    cancel_event.set()
    context = JobContext(tools, frozenset(), None)
    result = run_job(request, context, lambda *_: None, cancel_event)
    assert result.cancelled or result.succeeded
    if result.cancelled:
        assert not (sample_mkv.parent / "sample_converted.mkv").exists()


@pytest.fixture
def multilingual_mkv(tmp_path: Path, tools: FFmpegTools) -> Path:
    subtitles = tmp_path / "subtitles.srt"
    subtitles.write_text("1\n00:00:00,500 --> 00:00:01,500\nHello\n", encoding="utf-8")
    path = tmp_path / "in" / "film.mkv"
    path.parent.mkdir()
    subprocess.run(
        [
            tools.ffmpeg_path,
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x240:r=24:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=f=440:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=f=660:d=2",
            "-i",
            str(subtitles),
            *("-map", "0", "-map", "1", "-map", "2", "-map", "3"),
            *("-c:v", "libx264", "-c:a", "aac", "-c:s", "srt"),
            *("-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English"),
            *("-metadata:s:a:1", "language=jpn", "-metadata:s:s:0", "language=eng"),
            str(path),
        ],
        check=True,
    )
    return path


def test_dash_output_has_selectable_audio_and_subtitles(
    tmp_path: Path, tools: FFmpegTools, multilingual_mkv: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, multilingual_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(
            container="dash", video_codec="svt-av1", speed=0, use_gpu=False
        ),
        output_settings=OutputSettings(output_dir=str(tmp_path / "out")),
        source_root=multilingual_mkv.parent,
    )
    _, result = _run_recording_progress(request, tools)
    assert result.succeeded, result.error

    output_folder = tmp_path / "out" / "film_converted"
    manifest_path = output_folder / "manifest.mpd"
    subtitle_path = output_folder / "subtitle-3.eng.vtt"
    assert result.output_paths == [manifest_path, subtitle_path]
    assert subtitle_path.read_text(encoding="utf-8").startswith("WEBVTT")
    assert result.output_size > manifest_path.stat().st_size * 3

    namespace = "{urn:mpeg:dash:schema:mpd:2011}"
    adaptation_sets = list(
        ElementTree.parse(manifest_path).getroot().iter(f"{namespace}AdaptationSet")
    )
    assert [(a.get("contentType"), a.get("lang")) for a in adaptation_sets] == [
        ("video", None),
        ("audio", "eng"),
        ("audio", "jpn"),
        ("text", "eng"),
    ]
    assert adaptation_sets[1].findtext(f"{namespace}Label") == "English"
    segment_files = [path.name for path in output_folder.glob("chunk-stream*.webm")]
    assert segment_files


def test_failed_dash_job_removes_its_output_folder(
    tmp_path: Path, tools: FFmpegTools, multilingual_mkv: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, multilingual_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(container="dash", video_codec="vp9", use_gpu=False),
        output_settings=OutputSettings(),
    )
    multilingual_mkv.write_bytes(b"not a video any more")
    _, result = _run_recording_progress(request, tools)
    assert not result.succeeded
    assert not (multilingual_mkv.parent / "film_converted").exists()
    assert multilingual_mkv.exists()
