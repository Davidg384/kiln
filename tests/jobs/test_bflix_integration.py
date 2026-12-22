"""The Bflix preset against a real FFmpeg; skipped when FFmpeg is not installed."""

import json
import subprocess
import tempfile
import threading
from pathlib import Path

import pytest

from kiln.conversion.bflix import decide, plan_bflix_conversion, sample_windows
from kiln.conversion.mp4_boxes import index_comes_first
from kiln.ffmpeg.executables import FFmpegTools, list_compiled_encoders, locate_ffmpeg
from kiln.ffmpeg.probe import probe_media_file
from kiln.jobs.job import JobContext, JobRequest, JobResult, run_job
from kiln.jobs.size_check import run_size_check
from kiln.settings import EncodeSettings, OutputSettings
from tests.mp4_helpers import sidx_durations

INSTALLED_TOOLS = locate_ffmpeg()
pytestmark = pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed")
FILM_FPS = "24000/1001"
SAMPLE_FOLDERS = "kiln-size-check-*"


@pytest.fixture(scope="module")
def tools() -> FFmpegTools:
    assert INSTALLED_TOOLS is not None
    return INSTALLED_TOOLS


def _ffmpeg(tools: FFmpegTools, *args: str) -> None:
    subprocess.run(
        [tools.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", *args], check=True
    )


def _film_video(seconds: int, size: str = "192x108") -> tuple[str, ...]:
    return ("-f", "lavfi", "-i", f"testsrc2=s={size}:r={FILM_FPS}:d={seconds}")


_COPIED_LIKE_H264 = ("-c:v", "libx264", "-preset", "ultrafast", "-g", "250", "-sc_threshold", "0")


def _bflix_settings(**overrides: object) -> EncodeSettings:
    values: dict[str, object] = {"bflix": True, "speed": 0, "use_gpu": False, **overrides}
    return EncodeSettings(**values)  # type: ignore[arg-type]


def _run_bflix(tools: FFmpegTools, source: Path, output_dir: Path, **settings: object) -> JobResult:
    request = JobRequest(
        media_info=probe_media_file(tools.ffprobe_path, source),
        encode_settings=_bflix_settings(**settings),
        output_settings=OutputSettings(output_dir=str(output_dir)),
        source_root=source.parent,
    )
    context = JobContext(tools, frozenset(), list_compiled_encoders(tools.ffmpeg_path))
    return run_job(request, context, lambda *_: None, threading.Event())


def _sample_folders() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob(SAMPLE_FOLDERS))


def _packet_bytes_in(tools: FFmpegTools, path: Path, start: float, end: float) -> int:
    output = subprocess.run(
        [
            *(tools.ffprobe_path, "-v", "error", "-select_streams", "v:0"),
            *("-show_entries", "packet=pts_time,size", "-of", "json", str(path)),
        ],
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    return sum(
        int(packet["size"])
        for packet in json.loads(output)["packets"]
        if start <= float(packet["pts_time"]) < end
    )


def test_size_check_compares_three_samples_with_the_same_source_ranges(
    tmp_path: Path, tools: FFmpegTools
) -> None:
    source = tmp_path / "long.mkv"
    _ffmpeg(tools, *_film_video(200), *_COPIED_LIKE_H264, str(source))
    media_info = probe_media_file(tools.ffprobe_path, source)
    settings = _bflix_settings()
    plan = plan_bflix_conversion(
        media_info, settings, decide(media_info, settings), encodes_video=True
    )
    folders_before = _sample_folders()
    progress: list[float] = []

    check = run_size_check(tools, media_info, plan, progress.append, threading.Event())

    assert check is not None
    windows = sample_windows(media_info.duration)
    assert len(windows) == 3
    assert check.source_bytes == sum(
        _packet_bytes_in(tools, source, window.start, window.start + window.seconds)
        for window in windows
    )
    assert 0 < check.sample_bytes < check.source_bytes
    assert progress and max(progress) == pytest.approx(1.0, abs=0.05)
    assert _sample_folders() == folders_before


def test_cancelled_size_check_leaves_no_samples(tmp_path: Path, tools: FFmpegTools) -> None:
    source = tmp_path / "clip.mkv"
    _ffmpeg(tools, *_film_video(30), *_COPIED_LIKE_H264, str(source))
    media_info = probe_media_file(tools.ffprobe_path, source)
    settings = _bflix_settings()
    plan = plan_bflix_conversion(media_info, settings, decide(media_info, settings), True)
    folders_before = _sample_folders()
    cancel_event = threading.Event()
    cancel_event.set()

    assert run_size_check(tools, media_info, plan, lambda _: None, cancel_event) is None
    assert _sample_folders() == folders_before


def test_bflix_dash_export_copies_playable_video_and_encodes_other_audio(
    tmp_path: Path, tools: FFmpegTools
) -> None:
    subtitles = tmp_path / "subtitles.srt"
    subtitles.write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n", encoding="utf-8")
    source = tmp_path / "in" / "S01E01 Pilot.mkv"
    source.parent.mkdir()
    _ffmpeg(
        tools,
        *_film_video(60),
        *("-f", "lavfi", "-i", "sine=f=440:d=60"),
        *("-f", "lavfi", "-i", "aevalsrc=0.1*sin(440*2*PI*t)|0|0|0|0|0:c=5.1:s=48000:d=60"),
        *("-i", str(subtitles)),
        *("-map", "0", "-map", "1", "-map", "2", "-map", "3", *_COPIED_LIKE_H264),
        *("-c:a:0", "aac", "-c:a:1", "ac3", "-c:s", "srt"),
        *("-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=jpn"),
        str(source),
    )
    folders_before = _sample_folders()
    result = _run_bflix(tools, source, tmp_path / "out", bflix_min_saving_percent=90)

    assert result.succeeded, result.error
    assert result.outcome is not None and result.outcome.startswith("Copied video: AV1 would")
    export = tmp_path / "out" / "S01E01 Pilot"
    assert sorted(path.name for path in export.iterdir()) == [
        "manifest.mpd",
        "subtitle-3.und.vtt",
        "track-0.mp4",
        "track-1.mp4",
        "track-2.mp4",
    ]
    video, english, japanese = (
        probe_media_file(tools.ffprobe_path, export / f"track-{number}.mp4").streams[0]
        for number in range(3)
    )
    assert (video.codec, video.pix_fmt) == ("h264", "yuv420p")
    assert (english.codec, english.channels) == ("aac", 1)
    assert (japanese.codec, japanese.channels) == ("aac", 6)
    assert sum(sidx_durations(export / "track-0.mp4")) == pytest.approx(60, abs=1 / 23.976)
    assert _sample_folders() == folders_before
    assert source.exists()


@pytest.fixture
def plain_mp4(tmp_path: Path, tools: FFmpegTools) -> Path:
    source = tmp_path / "in" / "clip.mp4"
    source.parent.mkdir()
    _ffmpeg(
        tools,
        *_film_video(10),
        *("-f", "lavfi", "-i", "sine=d=10"),
        *_COPIED_LIKE_H264,
        *("-c:a", "aac", "-movflags", "+faststart", str(source)),
    )
    return source


def test_plain_mp4_that_bflix_plays_is_already_fine(
    tmp_path: Path, tools: FFmpegTools, plain_mp4: Path
) -> None:
    original = plain_mp4.read_bytes()
    result = _run_bflix(tools, plain_mp4, tmp_path / "out", bflix_min_saving_percent=90)

    assert result.skipped_reason == "Already fine", result.error
    assert not (tmp_path / "out").exists()
    assert plain_mp4.read_bytes() == original


def test_plain_mp4_with_its_index_last_is_remuxed(
    tmp_path: Path, tools: FFmpegTools, plain_mp4: Path
) -> None:
    index_last = plain_mp4.with_name("late index.mp4")
    _ffmpeg(tools, "-i", str(plain_mp4), "-c", "copy", str(index_last))
    plain_mp4.unlink()
    assert not index_comes_first(index_last)

    result = _run_bflix(tools, index_last, tmp_path / "out", bflix_min_saving_percent=90)

    assert result.succeeded and result.skipped_reason is None, result.error
    output = tmp_path / "out" / "late index.mp4"
    assert result.output_paths == [output]
    assert index_comes_first(output)
    assert probe_media_file(tools.ffprobe_path, output).streams[0].codec == "h264"


def test_unplayable_video_is_always_encoded_to_av1(tmp_path: Path, tools: FFmpegTools) -> None:
    source = tmp_path / "in" / "old.avi"
    source.parent.mkdir()
    _ffmpeg(tools, *_film_video(5), "-c:v", "mpeg4", "-q:v", "2", str(source))

    result = _run_bflix(tools, source, tmp_path / "out", bflix_min_saving_percent=90)

    assert result.succeeded, result.error
    assert result.outcome == "Encoded video to AV1: MPEG-4 yuv420p can't play in Bflix"
    converted = probe_media_file(tools.ffprobe_path, tmp_path / "out" / "old.mp4")
    assert converted.video_stream is not None and converted.video_stream.codec == "av1"
