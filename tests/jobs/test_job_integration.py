"""End-to-end jobs against a real FFmpeg; skipped when FFmpeg is not installed."""

import struct
import subprocess
import threading
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from kiln.conversion.dash import sidx_byte_range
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


STYLED_SUBTITLES = r"""[Script Info]
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,36,&H0000FFFF,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,10,10,10,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,{\i1}Hello{\i0} from ASS
"""  # noqa: E501
MPD = "{urn:mpeg:dash:schema:mpd:2011}"


def _run_ffmpeg(tools: FFmpegTools, *args: str) -> None:
    subprocess.run(
        [tools.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y", *args], check=True
    )


@pytest.fixture
def multilingual_mkv(tmp_path: Path, tools: FFmpegTools) -> Path:
    plain_subtitles = tmp_path / "subtitles.srt"
    plain_subtitles.write_text("1\n00:00:00,500 --> 00:00:01,500\nHello\n", encoding="utf-8")
    styled_subtitles = tmp_path / "subtitles.ass"
    styled_subtitles.write_text(STYLED_SUBTITLES, encoding="utf-8")
    path = tmp_path / "in" / "film.mkv"
    path.parent.mkdir()
    _run_ffmpeg(
        tools,
        *("-f", "lavfi", "-i", "testsrc2=s=320x240:r=24:d=2"),
        *("-f", "lavfi", "-i", "sine=f=440:d=2"),
        *("-f", "lavfi", "-i", "sine=f=660:d=2"),
        *("-i", str(plain_subtitles), "-i", str(styled_subtitles)),
        *("-map", "0", "-map", "1", "-map", "2", "-map", "3", "-map", "4"),
        *("-c:v", "libx264", "-c:a", "aac", "-c:s:0", "srt", "-c:s:1", "copy"),
        *("-metadata:s:a:0", "language=eng", "-metadata:s:a:0", "title=English"),
        *("-metadata:s:a:1", "language=jpn", "-metadata:s:s:0", "language=eng"),
        *("-metadata:s:s:1", "language=jpn", "-disposition:s:1", "forced"),
        str(path),
    )
    return path


def _adaptation_sets(manifest_path: Path) -> list[ElementTree.Element]:
    return list(ElementTree.parse(manifest_path).getroot().iter(f"{MPD}AdaptationSet"))


def test_dash_export_has_selectable_audio_and_subtitles(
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
    assert sorted(path.name for path in output_folder.iterdir()) == [
        "manifest.mpd",
        "subtitle-3.eng.vtt",
        "subtitle-4.jpn.ass",
        "subtitle-4.jpn.vtt",
        "track-0.mp4",
        "track-1.mp4",
        "track-2.mp4",
    ]
    assert result.output_paths == [
        output_folder / name
        for name in (
            "manifest.mpd",
            "subtitle-3.eng.vtt",
            "subtitle-4.jpn.vtt",
            "subtitle-4.jpn.ass",
        )
    ]
    assert (
        (output_folder / "subtitle-4.jpn.vtt")
        .read_text("utf-8")
        .endswith("<i>Hello</i> from ASS\n")
    )
    assert "{\\i1}Hello" in (output_folder / "subtitle-4.jpn.ass").read_text("utf-8")
    assert result.output_size == sum(path.stat().st_size for path in output_folder.iterdir())

    adaptation_sets = _adaptation_sets(output_folder / "manifest.mpd")
    assert [(a.get("id"), a.get("contentType"), a.get("lang")) for a in adaptation_sets] == [
        ("0", "video", None),
        ("1", "audio", "eng"),
        ("2", "audio", "jpn"),
        ("3", "text", "eng"),
        ("4", "text", "jpn"),
    ]
    assert adaptation_sets[1].findtext(f"{MPD}Label") == "English"
    roles = [a.find(f"{MPD}Role") for a in adaptation_sets[1:]]
    assert [role.get("value") for role in roles if role is not None] == [
        "main",
        "alternate",
        "subtitle",
        "forced-subtitle",
    ]
    for track_number in range(3):
        track = probe_media_file(tools.ffprobe_path, output_folder / f"track-{track_number}.mp4")
        assert [stream.codec for stream in track.streams] == ["av1" if track_number == 0 else "aac"]


def _sidx_durations(track_path: Path) -> list[float]:
    """Durations of the subsegments that the track's sidx box lists, in seconds."""
    first_byte, last_byte = sidx_byte_range(track_path)
    with track_path.open("rb") as file:
        file.seek(first_byte)
        box = file.read(last_byte - first_byte + 1)
    version = box[8]
    timescale = struct.unpack(">I", box[16:20])[0]
    references_start = 32 if version == 0 else 40
    (reference_count,) = struct.unpack(">H", box[references_start - 2 : references_start])
    durations = []
    for number in range(reference_count):
        offset = references_start + number * 12
        _, duration, _ = struct.unpack(">III", box[offset : offset + 12])
        durations.append(duration / timescale)
    return durations


@pytest.fixture
def copied_source(tmp_path: Path, tools: FFmpegTools) -> Path:
    """60 seconds at 23.976 fps with a keyframe every 10.4 seconds and two audio tracks."""
    path = tmp_path / "in" / "episode.mkv"
    path.parent.mkdir()
    _run_ffmpeg(
        tools,
        *("-f", "lavfi", "-i", "testsrc2=s=192x108:r=24000/1001:d=60"),
        *("-f", "lavfi", "-i", "sine=f=440:d=60", "-f", "lavfi", "-i", "sine=f=880:d=60"),
        *("-map", "0", "-map", "1", "-map", "2"),
        *("-c:v", "libx264", "-preset", "ultrafast", "-g", "250", "-sc_threshold", "0"),
        *("-c:a", "aac", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=jpn"),
        str(path),
    )
    return path


def test_copied_video_is_indexed_at_its_own_keyframes(
    tmp_path: Path, tools: FFmpegTools, copied_source: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, copied_source)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(
            container="dash", video_codec="copy", audio_codec="copy", use_gpu=False
        ),
        output_settings=OutputSettings(output_dir=str(tmp_path / "out")),
    )
    _, result = _run_recording_progress(request, tools)
    assert result.succeeded, result.error

    output_folder = tmp_path / "out" / "episode_converted"
    adaptation_sets = _adaptation_sets(output_folder / "manifest.mpd")
    for track_number, adaptation_set in enumerate(adaptation_sets):
        track_path = output_folder / f"track-{track_number}.mp4"
        representation = adaptation_set.find(f"{MPD}Representation")
        assert representation is not None
        assert representation.findtext(f"{MPD}BaseURL") == track_path.name
        segment_base = representation.find(f"{MPD}SegmentBase")
        assert segment_base is not None and representation.find(f"{MPD}SegmentList") is None
        first_byte, last_byte = sidx_byte_range(track_path)
        assert segment_base.get("indexRange") == f"{first_byte}-{last_byte}"
        initialization = segment_base.find(f"{MPD}Initialization")
        assert initialization is not None
        assert initialization.get("range") == f"0-{first_byte - 1}"

    video_durations = _sidx_durations(output_folder / "track-0.mp4")
    assert len(video_durations) == 6
    assert video_durations[0] == pytest.approx(250 * 1001 / 24000, abs=0.01)
    assert sum(video_durations) == pytest.approx(60, abs=1 / 23.976)
    for audio_track in ("track-1.mp4", "track-2.mp4"):
        assert sum(_sidx_durations(output_folder / audio_track)) == pytest.approx(60, abs=0.05)


def _write_test_video(path: Path, tools: FFmpegTools, seconds: int) -> None:
    _run_ffmpeg(
        tools,
        *("-f", "lavfi", "-i", f"testsrc2=s=160x120:r=10:d={seconds}"),
        *("-f", "lavfi", "-i", f"sine=d={seconds}"),
        *("-c:v", "libx264", "-c:a", "aac", str(path)),
    )


def _overwriting_dash_request(source: Path, tools: FFmpegTools) -> JobRequest:
    return JobRequest(
        media_info=probe_media_file(tools.ffprobe_path, source),
        encode_settings=EncodeSettings(
            container="dash", video_codec="h264", speed=0, use_gpu=False
        ),
        output_settings=OutputSettings(overwrite=True),
    )


def _file_contents(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


OLD_WEBM_EXPORT = {
    "manifest.mpd": b"<MPD/>",
    "init-stream0.webm": b"old",
    "init-stream1.webm": b"old",
    "chunk-stream0-00001.webm": b"old",
    "chunk-stream1-00001.webm": b"old",
    "subtitle-2.eng.vtt": b"WEBVTT\n",
    "poster.jpg": b"not made by Kiln",
}


@pytest.fixture
def old_webm_export(tmp_path: Path, tools: FFmpegTools) -> tuple[Path, Path]:
    """A source and an export of it in the old WebM layout, with a file of the user's added."""
    source = tmp_path / "clip.mkv"
    _write_test_video(source, tools, seconds=2)
    output_folder = tmp_path / "clip_converted"
    output_folder.mkdir()
    for name, contents in OLD_WEBM_EXPORT.items():
        (output_folder / name).write_bytes(contents)
    return source, output_folder


def test_new_export_replaces_an_old_webm_export(
    tools: FFmpegTools, old_webm_export: tuple[Path, Path]
) -> None:
    source, output_folder = old_webm_export
    _, result = _run_recording_progress(_overwriting_dash_request(source, tools), tools)
    assert result.succeeded, result.error

    contents = _file_contents(output_folder)
    assert contents.pop("poster.jpg") == b"not made by Kiln"
    assert sorted(contents) == ["manifest.mpd", "track-0.mp4", "track-1.mp4"]
    assert result.output_size == sum(len(content) for content in contents.values())
    assert result.output_paths == [output_folder / "manifest.mpd"]
    replaced = probe_media_file(tools.ffprobe_path, output_folder / "manifest.mpd")
    assert replaced.duration == pytest.approx(2, abs=0.2)


def test_failed_dash_job_leaves_no_export_folder(
    tmp_path: Path, tools: FFmpegTools, multilingual_mkv: Path
) -> None:
    media_info = probe_media_file(tools.ffprobe_path, multilingual_mkv)
    request = JobRequest(
        media_info=media_info,
        encode_settings=EncodeSettings(container="dash", video_codec="h264", use_gpu=False),
        output_settings=OutputSettings(),
    )
    multilingual_mkv.write_bytes(b"not a video any more")
    _, result = _run_recording_progress(request, tools)
    assert not result.succeeded
    assert not (multilingual_mkv.parent / "film_converted").exists()
    assert multilingual_mkv.exists()


def test_failed_replacement_keeps_the_previous_export(
    tools: FFmpegTools, old_webm_export: tuple[Path, Path]
) -> None:
    source, output_folder = old_webm_export
    request = _overwriting_dash_request(source, tools)
    source.write_bytes(b"not a video any more")
    _, result = _run_recording_progress(request, tools)
    assert not result.succeeded and result.error
    assert _file_contents(output_folder) == OLD_WEBM_EXPORT


def test_cancelled_replacement_keeps_the_previous_export(
    tools: FFmpegTools, old_webm_export: tuple[Path, Path]
) -> None:
    source, output_folder = old_webm_export
    request = _overwriting_dash_request(source, tools)
    cancel_event = threading.Event()
    cancel_event.set()
    result = run_job(request, _job_context(tools), lambda *_: None, cancel_event)
    if result.cancelled:
        assert _file_contents(output_folder) == OLD_WEBM_EXPORT
    else:
        assert result.succeeded, result.error


def test_unpublishable_replacement_reports_an_error_and_keeps_the_previous_export(
    tools: FFmpegTools, old_webm_export: tuple[Path, Path]
) -> None:
    source, output_folder = old_webm_export
    (output_folder / "track-1.mp4").mkdir()
    _, result = _run_recording_progress(_overwriting_dash_request(source, tools), tools)
    assert result.error and "Could not replace the previous output" in result.error
    assert _file_contents(output_folder) == OLD_WEBM_EXPORT
    assert (output_folder / "track-1.mp4").is_dir()
