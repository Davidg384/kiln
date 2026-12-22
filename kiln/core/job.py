"""Processing one queued file: track extraction, conversion and source clean-up."""

import dataclasses
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from send2trash import send2trash

from kiln.core.commands import (
    TrackOutput,
    build_conversion_args,
    build_extraction_args,
    default_extract_streams,
    plan_track_outputs,
)
from kiln.core.estimator import estimate_conversion_size, estimate_extraction_size
from kiln.core.ffmpeg_tools import FFmpegTools
from kiln.core.media_info import MediaInfo, StreamInfo
from kiln.core.paths import (
    available_path,
    conversion_output_path,
    same_path,
    tracks_directory,
)
from kiln.core.plan import PlanError, plan_conversion
from kiln.core.runner import Progress, run_ffmpeg
from kiln.core.settings import EncodeSettings, OutputSettings

_EXTRACTION_WEIGHT = 0.15

ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class JobContext:
    tools: FFmpegTools
    gpu_encoders: frozenset[str] = frozenset()
    available_encoders: frozenset[str] | None = None


@dataclass(frozen=True)
class JobRequest:
    info: MediaInfo
    encode: EncodeSettings
    output: OutputSettings
    source_root: Path | None = None
    selected_tracks: frozenset[int] | None = None

    @property
    def extracts_tracks(self) -> bool:
        return self.output.extract_mkv_tracks and self.info.is_mkv

    @property
    def converts(self) -> bool:
        return not (self.extracts_tracks and self.output.extract_only)

    def extraction_streams(self) -> list[StreamInfo]:
        if self.selected_tracks is None:
            return default_extract_streams(self.info, self.output.extract_subtitles)
        return [s for s in self.info.streams if s.index in self.selected_tracks]


@dataclass(frozen=True)
class Estimate:
    size: int | None
    error: str | None = None
    warnings: tuple[str, ...] = ()


@dataclass
class JobResult:
    outputs: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    log: str = ""
    cancelled: bool = False
    source_deleted: bool = False

    @property
    def success(self) -> bool:
        return self.error is None and not self.cancelled


@dataclass(frozen=True)
class _Step:
    label: str
    args: list[str]
    outputs: list[Path]
    weight: float


def estimate_job(request: JobRequest, context: JobContext) -> Estimate:
    size = 0
    warnings: tuple[str, ...] = ()
    if request.extracts_tracks:
        size += estimate_extraction_size(request.info, request.extraction_streams())
    if request.converts:
        try:
            plan = plan_conversion(
                request.info, request.encode, context.gpu_encoders, context.available_encoders
            )
        except PlanError as exc:
            return Estimate(None, str(exc))
        size += estimate_conversion_size(request.info, plan)
        warnings = tuple(plan.warnings)
    return Estimate(size, None, warnings)


def _extraction_step(request: JobRequest, context: JobContext, weight: float) -> _Step | None:
    streams = request.extraction_streams()
    if not streams:
        return None
    source = request.info.path
    directory = tracks_directory(source, request.source_root, request.output)
    outputs: list[TrackOutput] = []
    for track in plan_track_outputs(request.info, streams, directory):
        path = available_path(track.path, request.output.overwrite, protected=source)
        outputs.append(dataclasses.replace(track, path=path))
    args = build_extraction_args(context.tools.ffmpeg, request.info, outputs)
    return _Step("Extracting tracks", args, [o.path for o in outputs], weight)


def _conversion_step(
    request: JobRequest, context: JobContext, weight: float, warnings: list[str]
) -> _Step:
    plan = plan_conversion(
        request.info, request.encode, context.gpu_encoders, context.available_encoders
    )
    warnings.extend(plan.warnings)
    source = request.info.path
    target = conversion_output_path(
        source, request.source_root, request.output, plan.container.extension
    )
    target = available_path(target, request.output.overwrite, protected=source)
    args = build_conversion_args(context.tools.ffmpeg, request.info, plan, target)
    label = "Encoding (GPU)" if plan.uses_gpu else "Encoding"
    return _Step(label, args, [target], weight)


def _plan_steps(request: JobRequest, context: JobContext, warnings: list[str]) -> list[_Step]:
    steps = []
    extraction_weight = _EXTRACTION_WEIGHT if request.converts else 1.0
    if request.extracts_tracks and (step := _extraction_step(request, context, extraction_weight)):
        steps.append(step)
    if request.converts:
        steps.append(
            _conversion_step(request, context, 1.0 - sum(s.weight for s in steps), warnings)
        )
    return steps


def _remove_files(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _delete_source(source: Path, outputs: list[Path], to_recycle_bin: bool) -> None:
    if not outputs or any(same_path(p, source) or not p.is_file() for p in outputs):
        raise OSError("outputs are missing, so the source was kept")
    if to_recycle_bin:
        send2trash(str(source))
    else:
        source.unlink()


def _error_summary(error_output: str, returncode: int) -> str:
    lines = [line for line in error_output.splitlines() if line.strip()]
    return lines[-1] if lines else f"FFmpeg exited with code {returncode}"


def run_job(
    request: JobRequest,
    context: JobContext,
    on_progress: ProgressCallback,
    cancel_event: threading.Event,
) -> JobResult:
    result = JobResult()
    try:
        steps = _plan_steps(request, context, result.warnings)
    except PlanError as exc:
        result.error = str(exc)
        return result
    if not steps:
        result.error = "No tracks selected to extract"
        return result

    duration = request.info.duration
    completed = 0.0
    for step in steps:
        for path in step.outputs:
            path.parent.mkdir(parents=True, exist_ok=True)

        def report(progress: Progress, step: _Step = step, base: float = completed) -> None:
            fraction = min(1.0, progress.seconds / duration) if duration else 0.0
            speed = f" · {progress.speed:.2f}×" if progress.speed else ""
            on_progress(base + step.weight * fraction, f"{step.label}{speed}")

        on_progress(completed, step.label)
        run = run_ffmpeg(step.args, report, cancel_event)
        if not run.ok:
            _remove_files(step.outputs)
            result.cancelled = run.cancelled
            result.error = (
                None if run.cancelled else _error_summary(run.error_output, run.returncode)
            )
            result.log = run.error_output
            return result
        result.outputs.extend(step.outputs)
        completed += step.weight

    on_progress(1.0, "Done")
    if request.output.delete_source:
        try:
            _delete_source(request.info.path, result.outputs, request.output.use_recycle_bin)
            result.source_deleted = True
        except OSError as exc:
            result.warnings.append(f"Could not delete the source file: {exc}")
    return result
