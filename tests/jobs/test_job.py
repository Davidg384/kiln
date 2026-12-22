"""Source clean-up after a job, with FFmpeg replaced by a stand-in that writes the outputs."""

import threading
from pathlib import Path

import pytest

from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.process import FFmpegRunResult
from kiln.jobs import job
from kiln.jobs.job import JobContext, JobRequest, JobResult, run_job
from kiln.settings import EncodeSettings, OutputSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

VALID_MANIFEST = '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period/></MPD>'
MANIFEST_WITHOUT_PERIOD = '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"/>'
TRUNCATED_MANIFEST = '<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period>'


@pytest.fixture
def source(tmp_path: Path) -> Path:
    path = tmp_path / "film.mkv"
    path.write_bytes(b"original video")
    return path


def _run_dash_job(
    monkeypatch: pytest.MonkeyPatch, source: Path, manifest: str, *, delete_source: bool = True
) -> JobResult:
    def write_dash_outputs(args: list[str], *_: object) -> FFmpegRunResult:
        output_folder = source.parent / "film_converted"
        (output_folder / "manifest.mpd").write_text(manifest, encoding="utf-8")
        (output_folder / "subtitle-2.eng.vtt").write_text("WEBVTT\n", encoding="utf-8")
        return FFmpegRunResult(returncode=0, cancelled=False, error_output="")

    monkeypatch.setattr(job, "run_ffmpeg", write_dash_outputs)
    request = JobRequest(
        media_info=make_media_info(
            video_stream(0), audio_stream(1), subtitle_stream(2), path=str(source)
        ),
        encode_settings=EncodeSettings(container="dash", video_codec="vp9", use_gpu=False),
        output_settings=OutputSettings(delete_source=delete_source, use_recycle_bin=False),
    )
    context = JobContext(FFmpegTools("ffmpeg", "ffprobe"))
    return run_job(request, context, lambda *_: None, threading.Event())


@pytest.mark.parametrize("manifest", [MANIFEST_WITHOUT_PERIOD, TRUNCATED_MANIFEST])
def test_source_is_kept_when_dash_finishing_fails(
    monkeypatch: pytest.MonkeyPatch, source: Path, manifest: str
) -> None:
    result = _run_dash_job(monkeypatch, source, manifest)

    assert result.succeeded, result.error
    assert source.read_bytes() == b"original video"
    assert not result.source_deleted
    assert all(path.is_file() for path in result.output_paths)
    assert result.source_kept_reason is not None
    assert "DASH manifest" in result.source_kept_reason
    assert result.source_kept_reason in result.warnings
    assert any("source file was kept" in warning for warning in result.warnings)


def test_dash_finishing_failure_only_warns_when_not_deleting_the_source(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result = _run_dash_job(monkeypatch, source, MANIFEST_WITHOUT_PERIOD, delete_source=False)

    assert result.succeeded, result.error
    assert source.exists()
    assert result.source_kept_reason is None
    assert len(result.warnings) == 1 and "DASH manifest" in result.warnings[0]


def test_source_is_deleted_when_dash_finishing_succeeds(
    monkeypatch: pytest.MonkeyPatch, source: Path
) -> None:
    result = _run_dash_job(monkeypatch, source, VALID_MANIFEST)

    assert result.succeeded, result.error
    assert result.source_deleted and not source.exists()
