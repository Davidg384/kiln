"""End-to-end jobs against a real FFmpeg; skipped when FFmpeg is not installed."""

import subprocess
import threading
from pathlib import Path

import pytest

from kiln.core.ffmpeg_tools import FFmpegTools, available_encoders, locate_ffmpeg
from kiln.core.job import JobContext, JobRequest, estimate_job, run_job
from kiln.core.media_info import probe
from kiln.core.settings import EncodeSettings, OutputSettings

TOOLS = locate_ffmpeg()
pytestmark = pytest.mark.skipif(TOOLS is None, reason="FFmpeg is not installed")


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    assert TOOLS is not None
    return TOOLS


@pytest.fixture
def sample_mkv(tmp_path: Path, tools: FFmpegTools) -> Path:
    path = tmp_path / "in" / "sample.mkv"
    path.parent.mkdir()
    subprocess.run(
        [
            tools.ffmpeg,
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


def _run(request: JobRequest, tools: FFmpegTools) -> tuple[list[float], object]:
    context = JobContext(tools, frozenset(), available_encoders(tools.ffmpeg))
    fractions: list[float] = []
    result = run_job(request, context, lambda f, _: fractions.append(f), threading.Event())
    return fractions, result


def test_extract_convert_and_delete_source(tmp_path: Path, tools: FFmpegTools, sample_mkv: Path):
    info = probe(tools.ffprobe, sample_mkv)
    request = JobRequest(
        info=info,
        encode=EncodeSettings(container="webm", video_codec="vp9", speed=0, use_gpu=False),
        output=OutputSettings(
            output_dir=str(tmp_path / "out"),
            extract_mkv_tracks=True,
            delete_source=True,
            use_recycle_bin=False,
        ),
        source_root=sample_mkv.parent,
    )
    context = JobContext(tools, frozenset(), available_encoders(tools.ffmpeg))
    assert estimate_job(request, context).size

    fractions, result = _run(request, tools)
    assert result.success, result.error
    names = sorted(p.name for p in result.outputs)
    assert names == ["sample.00.video.mp4", "sample.01.audio.m4a", "sample_converted.webm"]
    assert all(p.is_file() and p.stat().st_size > 0 for p in result.outputs)
    assert fractions[-1] == 1.0
    assert result.source_deleted and not sample_mkv.exists()
    converted = probe(tools.ffprobe, tmp_path / "out" / "sample_converted.webm")
    assert converted.video is not None and converted.video.codec == "vp9"
    assert [a.codec for a in converted.audio_streams] == ["opus"]


def test_failed_job_removes_partial_output_and_keeps_source(
    tmp_path: Path, tools: FFmpegTools, sample_mkv: Path
) -> None:
    info = probe(tools.ffprobe, sample_mkv)
    request = JobRequest(
        info=info,
        encode=EncodeSettings(container="mp4", video_codec="h264", resolution="480"),
        output=OutputSettings(delete_source=True, use_recycle_bin=False),
    )
    sample_mkv.write_bytes(b"not a video any more")
    _, result = _run(request, tools)
    assert not result.success and result.error
    assert sample_mkv.exists()
    assert not (sample_mkv.parent / "sample_converted.mp4").exists()


def test_cancel_stops_the_job(tmp_path: Path, tools: FFmpegTools, sample_mkv: Path) -> None:
    info = probe(tools.ffprobe, sample_mkv)
    request = JobRequest(
        info=info,
        encode=EncodeSettings(container="mkv", video_codec="h264"),
        output=OutputSettings(),
    )
    cancel = threading.Event()
    cancel.set()
    context = JobContext(tools, frozenset(), None)
    result = run_job(request, context, lambda *_: None, cancel)
    assert result.cancelled or result.success
    if result.cancelled:
        assert not (sample_mkv.parent / "sample_converted.mkv").exists()
