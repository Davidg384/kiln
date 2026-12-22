"""Bflix jobs with FFmpeg and the size check replaced by stand-ins."""

import dataclasses
import struct
import threading
from pathlib import Path

import pytest

from kiln.conversion.bflix import SizeCheck
from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.ffmpeg.process import FFmpegRunResult
from kiln.jobs import bflix_job, job
from kiln.jobs.job import JobContext, JobRequest, JobResult, run_job
from kiln.settings import EncodeSettings, OutputSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

INDEXED_TRACK = b"".join(
    struct.pack(">I4s", size, kind) + bytes(size - 8)
    for kind, size in ((b"ftyp", 24), (b"moov", 100), (b"sidx", 44), (b"moof", 50))
)
FFMPEG_MANIFEST = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
<AdaptationSet id="0"><Representation id="0"><BaseURL>track-0.mp4</BaseURL>
<SegmentList><Initialization range="0-1"/></SegmentList></Representation></AdaptationSet>
</Period></MPD>"""
SMALL_SAVING = SizeCheck(sample_bytes=960, source_bytes=1000)
BIG_SAVING = SizeCheck(sample_bytes=500, source_bytes=1000)


def _mp4_bytes(index_first: bool) -> bytes:
    moov = struct.pack(">I4s", 16, b"moov") + bytes(8)
    mdat = struct.pack(">I4s", 16, b"mdat") + b"original"
    ftyp = struct.pack(">I4s", 16, b"ftyp") + bytes(8)
    return ftyp + (moov + mdat if index_first else mdat + moov)


def _aac(index: int = 1, **overrides: object) -> StreamInfo:
    return audio_stream(index, **{"codec": "aac", "channels": 2, **overrides})


class FakeTools:
    """Writes what FFmpeg would and records each command."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, size_check: SizeCheck | None) -> None:
        self.commands: list[list[str]] = []
        self.size_checks = 0
        monkeypatch.setattr(job, "run_ffmpeg", self._run_ffmpeg)
        monkeypatch.setattr(bflix_job, "run_size_check", self._run_size_check)
        self._size_check = size_check

    def _run_ffmpeg(self, args: list[str], *_: object) -> FFmpegRunResult:
        self.commands.append(args)
        if "dash" in args:
            ffmpeg_manifest = Path(args[args.index("dash") + 1])
            ffmpeg_manifest.write_text(FFMPEG_MANIFEST, encoding="utf-8")
            (ffmpeg_manifest.parent / "track-0.mp4").write_bytes(INDEXED_TRACK)
        else:
            Path(args[-1]).write_bytes(_mp4_bytes(index_first=True))
        return FFmpegRunResult(returncode=0, cancelled=False, error_output="")

    def _run_size_check(self, *_: object) -> SizeCheck | None:
        self.size_checks += 1
        return self._size_check


def _source(tmp_path: Path, name: str, contents: bytes = b"original video") -> Path:
    path = tmp_path / name
    path.write_bytes(contents)
    return path


def _run(media_info: MediaInfo, *, delete_source: bool = True, **settings: object) -> JobResult:
    encode_settings = dataclasses.replace(EncodeSettings(bflix=True, use_gpu=False), **settings)
    request = JobRequest(
        media_info=media_info,
        encode_settings=encode_settings,
        output_settings=OutputSettings(delete_source=delete_source, use_recycle_bin=False),
    )
    context = JobContext(FFmpegTools("ffmpeg", "ffprobe"))
    return run_job(request, context, lambda *_: None, threading.Event())


def _media_info(source: Path, *streams: StreamInfo) -> MediaInfo:
    media_info = make_media_info(*streams, path=str(source))
    if source.suffix == ".mp4":
        return dataclasses.replace(media_info, format_name="mov,mp4,m4a,3gp,3g2,mj2")
    return media_info


def test_file_with_only_image_subtitles_is_skipped_and_kept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, SMALL_SAVING)
    source = _source(tmp_path, "episode.mkv")
    result = _run(
        _media_info(source, video_stream(0), _aac(), subtitle_stream(2, "hdmv_pgs_subtitle"))
    )

    assert result.succeeded
    assert result.skipped_reason == "Skipped: only image subtitles"
    assert source.read_bytes() == b"original video" and not result.source_deleted
    assert tools.commands == [] and tools.size_checks == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["episode.mkv"]


def test_source_is_kept_when_tracks_were_left_out(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    FakeTools(monkeypatch, SMALL_SAVING)
    source = _source(tmp_path, "episode.mkv")
    result = _run(
        _media_info(
            source,
            video_stream(0),
            _aac(),
            subtitle_stream(2),
            subtitle_stream(3, "dvd_subtitle"),
        )
    )

    assert result.succeeded, result.error
    assert source.exists() and not result.source_deleted
    assert result.source_kept_reason == "some tracks were left out"
    assert any("Left out 1 track(s)" in warning for warning in result.warnings)
    assert (tmp_path / "episode" / "manifest.mpd").is_file()


def test_dash_export_keeps_the_source_name_and_reports_the_size_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, SMALL_SAVING)
    source = _source(tmp_path, "S01E02 Pilot.mkv")
    result = _run(_media_info(source, video_stream(0), _aac(1), _aac(2, language="jpn")))

    assert result.succeeded, result.error
    assert result.outcome == "Copied video: AV1 would save only 4%"
    assert result.output_paths == [tmp_path / "S01E02 Pilot" / "manifest.mpd"]
    assert result.source_deleted
    (command,) = tools.commands
    assert command[command.index("-c:v") + 1] == "copy"


def test_size_check_saving_enough_encodes_to_av1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, BIG_SAVING)
    source = _source(tmp_path, "episode.mkv")
    result = _run(_media_info(source, video_stream(0), _aac()))

    assert result.outcome == "Encoded video to AV1: saves about 50%"
    (command,) = tools.commands
    assert command[command.index("-c:v") + 1] == "libsvtav1"
    assert result.output_paths == [tmp_path / "episode.mp4"]


def test_unplayable_video_is_encoded_without_a_size_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, SMALL_SAVING)
    monkeypatch.setattr(job, "output_size_warning", lambda *_: "The AV1 video is larger")
    source = _source(tmp_path, "episode.mkv")
    result = _run(_media_info(source, video_stream(0, codec="hevc"), _aac()))

    assert tools.size_checks == 0
    assert result.outcome == "Encoded video to AV1: HEVC yuv420p can't play in Bflix"
    assert "The AV1 video is larger" in result.warnings
    (command,) = tools.commands
    assert command[command.index("-c:v") + 1] == "libsvtav1"


def test_plain_mp4_that_bflix_plays_is_already_fine(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, SMALL_SAVING)
    original = _mp4_bytes(index_first=True)
    source = _source(tmp_path, "episode.mp4", original)
    result = _run(_media_info(source, video_stream(0), _aac()))

    assert result.skipped_reason == "Already fine"
    assert result.outcome == "Copied video: AV1 would save only 4%"
    assert tools.commands == [] and not result.output_paths
    assert source.read_bytes() == original and not result.source_deleted


def test_plain_mp4_with_its_index_last_is_remuxed_beside_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, SMALL_SAVING)
    original = _mp4_bytes(index_first=False)
    source = _source(tmp_path, "episode.mp4", original)
    result = _run(_media_info(source, video_stream(0), _aac()), delete_source=False)

    assert result.skipped_reason is None and result.succeeded, result.error
    assert result.output_paths == [tmp_path / "episode_converted.mp4"]
    (command,) = tools.commands
    assert "+faststart" in command
    assert source.read_bytes() == original


def test_cancelling_the_size_check_cancels_the_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    tools = FakeTools(monkeypatch, size_check=None)
    source = _source(tmp_path, "episode.mkv")
    result = _run(_media_info(source, video_stream(0), _aac()))

    assert result.cancelled and tools.commands == []
    assert source.exists()
