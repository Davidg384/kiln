"""DASH jobs with FFmpeg replaced by a stand-in that writes the outputs."""

import struct
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.process import FFmpegProgress, FFmpegRunResult
from kiln.jobs import job
from kiln.jobs.job import JobContext, JobRequest, JobResult, estimate_job, run_job
from kiln.settings import EncodeSettings, OutputSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

VALID_MANIFEST = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>
<AdaptationSet id="0"><Representation id="0"><BaseURL>track-0.mp4</BaseURL>
<SegmentList><Initialization range="0-1"/></SegmentList></Representation></AdaptationSet>
</Period></MPD>"""
MANIFEST_WITHOUT_PERIOD = '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"/>'
TRUNCATED_MANIFEST = '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>'
INDEXED_TRACK = b"".join(
    struct.pack(">I4s", size, kind) + bytes(size - 8)
    for kind, size in ((b"ftyp", 24), (b"moov", 100), (b"sidx", 44), (b"moof", 50))
)
UNINDEXED_TRACK = INDEXED_TRACK[:124]
EARLIER_EXPORT = {"manifest.mpd": b"earlier", "track-0.mp4": b"earlier"}


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "film.mkv"
    path.write_bytes(b"original video")
    return path


def _export_folder(source: Path) -> Path:
    return source.parent / "film_converted"


def _folder_contents(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def _run_dash_job(
    monkeypatch: pytest.MonkeyPatch,
    source: Path,
    manifest: str = VALID_MANIFEST,
    track: bytes = INDEXED_TRACK,
    *,
    delete_source: bool = True,
    subtitle_codec: str = "subrip",
    subtitle_cues: str = "",
    failures: list[str] | None = None,
) -> JobResult:
    remaining_failures = list(failures or [])

    def write_dash_outputs(args: list[str], *_: object) -> FFmpegRunResult:
        ffmpeg_manifest = Path(args[args.index("dash") + 1])
        assert ffmpeg_manifest.parent.name == ".kiln-partial"
        assert ffmpeg_manifest.name != "manifest.mpd"
        assert not ffmpeg_manifest.exists()
        ffmpeg_manifest.write_text(manifest, encoding="utf-8")
        if remaining_failures:
            return FFmpegRunResult(
                returncode=1, cancelled=False, error_output=remaining_failures.pop(0)
            )
        (ffmpeg_manifest.parent / "track-0.mp4").write_bytes(track)
        (ffmpeg_manifest.parent / "subtitle-2.eng.vtt").write_text(
            f"WEBVTT\n{subtitle_cues}", encoding="utf-8"
        )
        if subtitle_codec == "ass":
            (ffmpeg_manifest.parent / "subtitle-2.eng.ass").write_text("[Script Info]\n")
        return FFmpegRunResult(returncode=0, cancelled=False, error_output="")

    monkeypatch.setattr(job, "run_ffmpeg", write_dash_outputs)
    request = JobRequest(
        media_info=make_media_info(
            video_stream(0), audio_stream(1), subtitle_stream(2, subtitle_codec), path=str(source)
        ),
        encode_settings=EncodeSettings(container="dash", video_codec="h264", use_gpu=False),
        output_settings=OutputSettings(
            delete_source=delete_source, use_recycle_bin=False, overwrite=True
        ),
    )
    context = JobContext(FFmpegTools("ffmpeg", "ffprobe"))
    return run_job(request, context, lambda *_: None, threading.Event())


@pytest.mark.parametrize(
    ("manifest", "track"),
    [
        (MANIFEST_WITHOUT_PERIOD, INDEXED_TRACK),
        (TRUNCATED_MANIFEST, INDEXED_TRACK),
        (VALID_MANIFEST, UNINDEXED_TRACK),
    ],
    ids=["no period", "truncated manifest", "track without sidx"],
)
def test_job_fails_and_keeps_the_source_when_finishing_the_manifest_fails(
    monkeypatch: pytest.MonkeyPatch, source: Path, manifest: str, track: bytes
) -> None:
    result = _run_dash_job(monkeypatch, source, manifest, track)

    assert not result.succeeded
    assert result.error is not None and "DASH manifest" in result.error
    assert source.read_bytes() == b"original video"
    assert not result.source_deleted
    assert not _export_folder(source).exists()


def test_failed_finish_keeps_the_earlier_export(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    export_folder = _export_folder(source)
    export_folder.mkdir()
    for name, contents in EARLIER_EXPORT.items():
        (export_folder / name).write_bytes(contents)

    result = _run_dash_job(monkeypatch, source, track=UNINDEXED_TRACK)

    assert not result.succeeded
    assert _folder_contents(export_folder) == EARLIER_EXPORT
    assert source.exists()


def test_finished_export_replaces_the_earlier_one_and_deletes_the_source(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    export_folder = _export_folder(source)
    export_folder.mkdir()
    for name, contents in EARLIER_EXPORT.items():
        (export_folder / name).write_bytes(contents)

    result = _run_dash_job(monkeypatch, source)

    assert result.succeeded, result.error
    assert result.source_deleted and not source.exists()
    contents = _folder_contents(export_folder)
    assert sorted(contents) == ["manifest.mpd", "subtitle-2.eng.vtt", "track-0.mp4"]
    assert b'indexRange="124-167"' in contents["manifest.mpd"]
    assert result.output_paths == [
        export_folder / "manifest.mpd",
        export_folder / "subtitle-2.eng.vtt",
    ]


def test_drawings_are_removed_from_subtitles_made_from_styled_ones(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    cues = "\n00:01.000 --> 00:02.000\nm 0 0 l 5 5\n\n00:03.000 --> 00:04.000\nHello\n"

    result = _run_dash_job(monkeypatch, source, subtitle_codec="ass", subtitle_cues=cues)

    assert result.succeeded, result.error
    subtitles = _export_folder(source) / "subtitle-2.eng.vtt"
    assert subtitles.read_text(encoding="utf-8") == "WEBVTT\n\n00:03.000 --> 00:04.000\nHello\n"


def test_lines_repeated_in_cues_that_follow_on_are_joined(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    cues = "\n00:01.000 --> 00:02.000\nHello\n\n00:02.000 --> 00:03.000\nHello\n"

    result = _run_dash_job(monkeypatch, source, subtitle_cues=cues)

    assert result.succeeded, result.error
    subtitles = _export_folder(source) / "subtitle-2.eng.vtt"
    assert subtitles.read_text(encoding="utf-8") == "WEBVTT\n\n00:01.000 --> 00:03.000\nHello\n"


MANIFEST_NOT_REPLACED = (
    "[dash @ 0] failed to rename file ffmpeg-manifest.mpd.tmp to ffmpeg-manifest.mpd: "
    "Operation not permitted\n[out#0/dash @ 0] Task finished with error: Operation not permitted"
)


def test_export_is_started_again_when_its_manifest_could_not_be_replaced(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result = _run_dash_job(monkeypatch, source, failures=[MANIFEST_NOT_REPLACED] * 2)

    assert result.succeeded, result.error
    assert (_export_folder(source) / "manifest.mpd").exists()
    assert sum("started again" in warning for warning in result.warnings) == 2


def test_export_fails_when_its_manifest_could_not_be_replaced_three_times(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result = _run_dash_job(monkeypatch, source, failures=[MANIFEST_NOT_REPLACED] * 3)

    assert not result.succeeded
    assert result.error == "[out#0/dash @ 0] Task finished with error: Operation not permitted"
    assert source.exists()
    assert not _export_folder(source).exists()


def test_other_ffmpeg_failures_are_not_retried(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result = _run_dash_job(monkeypatch, source, failures=["Invalid data found", "unused"])

    assert result.error == "Invalid data found"
    assert not result.warnings


def _plain_request(source: Path, **settings: object) -> JobRequest:
    values: dict[str, object] = {"container": "mkv", "use_gpu": False, **settings}
    return JobRequest(
        media_info=make_media_info(video_stream(0), audio_stream(1), path=str(source)),
        encode_settings=EncodeSettings(**values),  # type: ignore[arg-type]
        output_settings=OutputSettings(),
    )


def test_progress_shows_fps_and_the_encode_is_timed(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    def encode(args: list[str], on_progress, *_: object) -> FFmpegRunResult:
        on_progress(FFmpegProgress(seconds=30.0, speed=3.6, fps=86.4))
        Path(args[-1]).write_bytes(b"encoded")
        return FFmpegRunResult(returncode=0, cancelled=False, error_output="")

    monkeypatch.setattr(job, "run_ffmpeg", encode)
    messages: list[str] = []
    result = run_job(
        _plain_request(source, video_codec="h264"),
        JobContext(FFmpegTools("ffmpeg", "ffprobe")),
        lambda _fraction, message: messages.append(message),
        threading.Event(),
    )

    assert result.succeeded, result.error
    assert "Encoding · 86 fps · 3.60×" in messages
    measurement = result.encode_measurement
    assert measurement is not None and measurement.video.encoder is not None
    assert measurement.video.encoder.name == "libx264" and measurement.pixels > 0


def test_estimate_includes_a_time_that_is_rough_until_the_encoder_is_measured(
    source: Path,
) -> None:
    context = JobContext(FFmpegTools("ffmpeg", "ffprobe"))
    request = _plain_request(source, video_codec="h264")
    rough = estimate_job(request, context)
    assert rough.seconds and not rough.seconds_measured

    plan = request.plan_conversion(context)
    assert plan.video is not None
    context.encode_speeds.record(plan.video, pixels=rough.seconds * 1e9, seconds=rough.seconds)
    measured = estimate_job(request, context)
    assert measured.seconds_measured and measured.seconds != rough.seconds

    copying = estimate_job(_plain_request(source, video_codec="copy"), context)
    assert copying.seconds is not None and copying.seconds < rough.seconds / 10
    assert copying.seconds_measured


def _run_dash_job_to_a_share(
    monkeypatch: pytest.MonkeyPatch, source: Path, free_bytes: int
) -> tuple[JobResult, list[Path]]:
    """A DASH job whose output folder counts as a network share."""
    manifests: list[Path] = []

    def write_dash_outputs(args: list[str], *_: object) -> FFmpegRunResult:
        ffmpeg_manifest = Path(args[args.index("dash") + 1])
        manifests.append(ffmpeg_manifest)
        ffmpeg_manifest.write_text(VALID_MANIFEST, encoding="utf-8")
        (ffmpeg_manifest.parent / "track-0.mp4").write_bytes(INDEXED_TRACK)
        return FFmpegRunResult(returncode=0, cancelled=False, error_output="")

    monkeypatch.setattr(job, "run_ffmpeg", write_dash_outputs)
    monkeypatch.setattr(job, "is_network_path", lambda path: path == _export_folder(source))
    monkeypatch.setattr(job.shutil, "disk_usage", lambda _path: SimpleNamespace(free=free_bytes))
    local = source.parent / "local temp"
    local.mkdir()
    monkeypatch.setattr(job.tempfile, "gettempdir", lambda: str(local))
    request = JobRequest(
        media_info=make_media_info(video_stream(0), audio_stream(1), path=str(source)),
        encode_settings=EncodeSettings(container="dash", video_codec="h264", use_gpu=False),
        output_settings=OutputSettings(delete_source=False, overwrite=True),
    )
    context = JobContext(FFmpegTools("ffmpeg", "ffprobe"))
    return run_job(request, context, lambda *_: None, threading.Event()), manifests


def test_a_dash_export_to_a_share_is_written_locally_and_copied_over(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result, (manifest,) = _run_dash_job_to_a_share(monkeypatch, source, free_bytes=10**12)

    assert result.succeeded, result.error
    assert manifest.parent.parent == source.parent / "local temp"
    export_folder = _export_folder(source)
    assert sorted(_folder_contents(export_folder)) == ["manifest.mpd", "track-0.mp4"]
    assert b'indexRange="124-167"' in (export_folder / "manifest.mpd").read_bytes()
    assert list((source.parent / "local temp").iterdir()) == []


def test_without_local_room_a_dash_export_to_a_share_is_written_there(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result, (manifest,) = _run_dash_job_to_a_share(monkeypatch, source, free_bytes=10)

    assert result.succeeded, result.error
    assert manifest.parent.parent == _export_folder(source)
    assert sorted(_folder_contents(_export_folder(source))) == ["manifest.mpd", "track-0.mp4"]
