"""Processing one queued file: track extraction, conversion and source clean-up."""

import contextlib
import dataclasses
import functools
import shutil
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from send2trash import send2trash

from kiln.conversion.arguments import build_conversion_args
from kiln.conversion.bflix import VideoAction, decide, plan_bflix_conversion
from kiln.conversion.dash import (
    FFMPEG_MANIFEST_FILE_NAME,
    MANIFEST_FILE_NAME,
    WORKING_FOLDER_NAME,
    complete_manifest,
    generated_files,
    subtitle_files,
)
from kiln.conversion.plan import ConversionPlan, PlanError, VideoPlan, plan_conversion
from kiln.conversion.size_estimate import estimate_conversion_size, estimate_extraction_size
from kiln.conversion.time_estimate import (
    EncodeSpeeds,
    copy_seconds,
    encode_seconds,
    estimate_conversion_seconds,
    output_pixels,
)
from kiln.conversion.track_extraction import (
    TrackOutput,
    build_extraction_args,
    default_extraction_streams,
    plan_track_outputs,
)
from kiln.conversion.webvtt import merge_repeated_cues, remove_styled_subtitle_leftovers
from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.ffmpeg.process import FFmpegProgress, FFmpegRunResult, run_ffmpeg
from kiln.files.drives import exclude_from_indexing, is_network_path
from kiln.files.output_paths import (
    available_output_path,
    conversion_output_path,
    dash_output_directory,
    is_same_path,
    tracks_directory,
)
from kiln.files.output_replacement import replace_output_files
from kiln.jobs.bflix_job import PreparedConversion, choose_bflix_conversion, output_size_warning
from kiln.jobs.size_check import SizeCheckError, sampled_seconds
from kiln.jobs.subtitle_ocr import (
    OCR_PROGRESS_WEIGHT,
    OCR_REASON,
    READING_SUBTITLES_LABEL,
    SubtitleOcrError,
    read_image_subtitles_into_new_folder,
)
from kiln.ocr.tools import OcrTools
from kiln.settings import EncodeSettings, OutputSettings

_EXTRACTION_PROGRESS_WEIGHT = 0.15
_PENDING_MANIFEST_FILE_NAME = "manifest.pending"
_MANIFEST_REPLACE_FAILED = "failed to rename file"
_DASH_RESTARTS = 2
_OCR_SPEED = 40.0  # Seconds of video seconv reads per second, per subtitle track.

ProgressCallback = Callable[[float, str], None]


@dataclass(frozen=True)
class JobContext:
    tools: FFmpegTools
    gpu_encoders: frozenset[str] = frozenset()
    available_encoders: frozenset[str] | None = None
    ocr_tools: OcrTools | None = None
    encode_speeds: EncodeSpeeds = field(default_factory=EncodeSpeeds)

    @property
    def ocr_languages(self) -> frozenset[str] | None:
        return self.ocr_tools.languages if self.ocr_tools else None


@dataclass(frozen=True)
class JobRequest:
    media_info: MediaInfo
    encode_settings: EncodeSettings
    output_settings: OutputSettings
    source_root: Path | None = None
    selected_tracks: frozenset[int] | None = None

    @property
    def extracts_tracks(self) -> bool:
        return self.output_settings.extract_mkv_tracks and self.media_info.is_mkv

    @property
    def converts(self) -> bool:
        return not (self.extracts_tracks and self.output_settings.extract_only)

    @property
    def uses_bflix(self) -> bool:
        return self.encode_settings.bflix and self.converts

    @property
    def conversion_output_settings(self) -> OutputSettings:
        """Bflix takes episode titles from file names, so its outputs keep the source's name."""
        if self.encode_settings.bflix:
            return dataclasses.replace(self.output_settings, filename_suffix="")
        return self.output_settings

    def extraction_streams(self) -> list[StreamInfo]:
        if self.selected_tracks is None:
            return default_extraction_streams(
                self.media_info, self.output_settings.extract_subtitles
            )
        return [
            stream for stream in self.media_info.streams if stream.index in self.selected_tracks
        ]

    def plan_conversion(
        self, context: JobContext, ocr_files: dict[int, Path] | None = None
    ) -> ConversionPlan:
        """The conversion to run. For Bflix, the one before the size check decides."""
        if self.encode_settings.bflix:
            decision = decide(self.media_info, self.encode_settings, context.ocr_languages)
            return plan_bflix_conversion(
                self.media_info,
                self.encode_settings,
                decision,
                decision.video is VideoAction.ENCODE,
                context.gpu_encoders,
                context.available_encoders,
            )
        return plan_conversion(
            self.media_info,
            self.encode_settings,
            context.gpu_encoders,
            context.available_encoders,
            context.ocr_languages,
            ocr_files,
        )


@dataclass(frozen=True)
class JobEstimate:
    size: int | None
    error: str | None = None
    warnings: tuple[str, ...] = ()
    seconds: float | None = None
    seconds_measured: bool = False  # Whether the time rests on encodes timed on this computer.


@dataclass(frozen=True)
class EncodeMeasurement:
    video: VideoPlan
    pixels: float
    seconds: float


@dataclass
class JobResult:
    output_paths: list[Path] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    ffmpeg_error_output: str = ""
    cancelled: bool = False
    source_deleted: bool = False
    source_kept_reason: str | None = None
    output_size: int = 0
    skipped_reason: str | None = None
    outcome: str | None = None
    encode_measurement: EncodeMeasurement | None = None

    @property
    def succeeded(self) -> bool:
        return self.error is None and not self.cancelled


@dataclass(frozen=True)
class _FFmpegStep:
    label: str
    args: list[str]
    output_paths: list[Path]
    progress_weight: float
    output_folder: Path | None = None
    output_folder_existed: bool = False
    working_folder: Path | None = None
    finish: Callable[[], str | None] | None = None  # Returns what went wrong, if anything.
    encoded_video: VideoPlan | None = None


def _size_check_seconds(request: JobRequest, context: JobContext) -> float:
    """Time for the size check that runs before a Bflix conversion."""
    media_info = request.media_info
    decision = decide(media_info, request.encode_settings, context.ocr_languages)
    seconds = 0.0
    if decision.video is VideoAction.CHECK_SIZE and media_info.duration:
        encoding_plan = plan_bflix_conversion(
            media_info,
            request.encode_settings,
            decision,
            True,
            context.gpu_encoders,
            context.available_encoders,
        )
        if encoding_plan.video is not None and encoding_plan.video.encoder is not None:
            checked = sampled_seconds(media_info.duration)
            seconds += encode_seconds(encoding_plan.video, checked, context.encode_speeds)
    return seconds


def estimate_job(request: JobRequest, context: JobContext) -> JobEstimate:
    total_size = 0
    total_seconds = 0.0
    measured = True
    warnings: tuple[str, ...] = ()
    media_info = request.media_info
    if request.extracts_tracks:
        total_size += estimate_extraction_size(media_info, request.extraction_streams())
        total_seconds += copy_seconds(media_info.file_size)
    if request.uses_bflix and (
        skip_reason := decide(
            media_info, request.encode_settings, context.ocr_languages
        ).skip_reason
    ):
        return JobEstimate(None, skip_reason)
    if request.converts:
        try:
            plan = request.plan_conversion(context)
            if request.uses_bflix:
                total_seconds += _size_check_seconds(request, context)
        except PlanError as exc:
            return JobEstimate(None, str(exc))
        total_seconds += len(plan.subtitles_read_with_ocr) * media_info.duration / _OCR_SPEED
        total_size += estimate_conversion_size(media_info, plan)
        total_seconds += estimate_conversion_seconds(
            plan, media_info.duration, media_info.file_size, context.encode_speeds
        )
        if plan.video is not None and plan.video.encoder is not None:
            measured = context.encode_speeds.is_measured(plan.video)
        warnings = tuple(plan.warnings)
    return JobEstimate(total_size, None, warnings, total_seconds, measured)


def _extraction_step(
    request: JobRequest, context: JobContext, progress_weight: float
) -> _FFmpegStep | None:
    streams = request.extraction_streams()
    if not streams:
        return None
    source = request.media_info.path
    directory = tracks_directory(source, request.source_root, request.output_settings)
    outputs: list[TrackOutput] = []
    for track in plan_track_outputs(request.media_info, streams, directory):
        path = available_output_path(
            track.path, request.output_settings.overwrite, protected_path=source
        )
        outputs.append(dataclasses.replace(track, path=path))
    args = build_extraction_args(context.tools.ffmpeg_path, request.media_info, outputs)
    return _FFmpegStep(
        "Extracting tracks", args, [output.path for output in outputs], progress_weight
    )


def _conversion_step(
    request: JobRequest, context: JobContext, plan: ConversionPlan, progress_weight: float
) -> _FFmpegStep:
    if plan.container.is_dash:
        return _dash_conversion_step(request, context, plan, progress_weight)
    source = request.media_info.path
    output_path = conversion_output_path(
        source, request.source_root, request.conversion_output_settings, plan.container.extension
    )
    output_path = available_output_path(
        output_path, request.output_settings.overwrite, protected_path=source
    )
    args = build_conversion_args(context.tools.ffmpeg_path, request.media_info, plan, output_path)
    return _FFmpegStep(
        _encoding_label(plan),
        args,
        [output_path],
        progress_weight,
        encoded_video=_encoded_video(plan),
    )


def _encoded_video(plan: ConversionPlan) -> VideoPlan | None:
    return plan.video if plan.video is not None and plan.video.encoder is not None else None


def _encoding_label(plan: ConversionPlan) -> str:
    return "Encoding (GPU)" if plan.uses_gpu else "Encoding"


def _complete_dash_manifest(manifest_path: Path, plan: ConversionPlan) -> str | None:
    try:
        for subtitle_file in subtitle_files(plan):
            path = manifest_path.parent / subtitle_file.name
            if subtitle_file.text_file is not None:
                shutil.copyfile(subtitle_file.text_file, path)
            elif subtitle_file.from_styled_track:
                remove_styled_subtitle_leftovers(path)
            if subtitle_file.codec == "webvtt":
                merge_repeated_cues(path)
        complete_manifest(manifest_path, plan)
    except (OSError, ValueError, SyntaxError) as exc:
        return f"Could not finish the DASH manifest: {exc}"
    return None


def _dash_working_folder(media_info: MediaInfo, output_folder: Path) -> Path:
    """Where FFmpeg writes a DASH export.

    FFmpeg replaces its manifest again and again while it writes, which fails when something
    has the manifest open: a media server's scan on a network share, or Windows Search here,
    which the working folder is excluded from. So for a share it writes on this computer when
    there is room, and the export is copied over.
    """
    local_root = Path(tempfile.gettempdir())
    if (
        is_network_path(output_folder)
        and shutil.disk_usage(local_root).free > 2 * media_info.file_size
    ):
        return local_root / f"kiln-dash-{uuid.uuid4().hex}"
    return available_output_path(output_folder / WORKING_FOLDER_NAME, overwrite=False)


def _copy_beside_output(working_folder: Path, output_folder: Path) -> tuple[Path, Path]:
    """The working folder inside ``output_folder`` and its manifest, copying one written elsewhere.

    The manifest is copied last, under a name programs that look for manifests ignore.
    """
    if working_folder.parent == output_folder:
        return working_folder, working_folder / FFMPEG_MANIFEST_FILE_NAME
    staging_folder = available_output_path(output_folder / WORKING_FOLDER_NAME, overwrite=False)
    pending_manifest = staging_folder / _PENDING_MANIFEST_FILE_NAME
    files = [path for path in working_folder.iterdir() if path.is_file()]
    copies = [
        (path, staging_folder / path.name)
        for path in files
        if path.name != FFMPEG_MANIFEST_FILE_NAME
    ]
    copies.append((working_folder / FFMPEG_MANIFEST_FILE_NAME, pending_manifest))
    try:
        staging_folder.mkdir()
        for origin, destination in copies:
            shutil.copyfile(origin, destination)
    except OSError:
        shutil.rmtree(staging_folder, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(working_folder, ignore_errors=True)
    return staging_folder, pending_manifest


def _dash_conversion_step(
    request: JobRequest,
    context: JobContext,
    plan: ConversionPlan,
    progress_weight: float,
) -> _FFmpegStep:
    source = request.media_info.path
    output_folder = available_output_path(
        dash_output_directory(source, request.source_root, request.conversion_output_settings),
        request.output_settings.overwrite,
        protected_path=source,
    )
    # FFmpeg writes into a working folder under another manifest name, so that a manifest.mpd
    # only ever exists once the export is complete. It is moved into place last.
    working_folder = _dash_working_folder(request.media_info, output_folder)
    working_manifest_path = working_folder / FFMPEG_MANIFEST_FILE_NAME
    args = build_conversion_args(
        context.tools.ffmpeg_path, request.media_info, plan, working_manifest_path
    )
    subtitle_paths = [output_folder / subtitle_file.name for subtitle_file in subtitle_files(plan)]
    return _FFmpegStep(
        _encoding_label(plan),
        args,
        [output_folder / MANIFEST_FILE_NAME, *subtitle_paths],
        progress_weight,
        output_folder=output_folder,
        output_folder_existed=output_folder.exists(),
        working_folder=working_folder,
        finish=functools.partial(_complete_dash_manifest, working_manifest_path, plan),
        encoded_video=_encoded_video(plan),
    )


def _plan_steps(
    request: JobRequest,
    context: JobContext,
    warnings: list[str],
    conversion_plan: ConversionPlan | None,
    total_weight: float,
) -> list[_FFmpegStep]:
    steps = []
    extraction_weight = total_weight * (_EXTRACTION_PROGRESS_WEIGHT if request.converts else 1.0)
    if request.extracts_tracks and (step := _extraction_step(request, context, extraction_weight)):
        steps.append(step)
    if request.converts:
        plan = conversion_plan or request.plan_conversion(context)
        warnings.extend(plan.warnings)
        remaining_weight = total_weight - sum(step.progress_weight for step in steps)
        steps.append(_conversion_step(request, context, plan, remaining_weight))
    return steps


def _remove_new_output_folder(step: _FFmpegStep) -> None:
    if step.output_folder is not None and not step.output_folder_existed:
        with contextlib.suppress(OSError):
            step.output_folder.rmdir()


def _delete_partial_outputs(step: _FFmpegStep) -> None:
    if step.working_folder is not None:
        shutil.rmtree(step.working_folder, ignore_errors=True)
        _remove_new_output_folder(step)
        return
    for path in step.output_paths:
        path.unlink(missing_ok=True)


def _publish_working_folder(step: _FFmpegStep) -> None:
    if step.working_folder is None or step.output_folder is None:
        return
    try:
        working_folder, manifest = _copy_beside_output(step.working_folder, step.output_folder)
        replace_output_files(
            working_folder,
            step.output_folder,
            generated_files(step.output_folder),
            completion_file=manifest,
            completion_name=MANIFEST_FILE_NAME,
        )
    except OSError:
        _remove_new_output_folder(step)
        raise


def _size_on_disk(step: _FFmpegStep) -> int:
    written_files = {path for path in step.output_paths if path.is_file()}
    if step.output_folder is not None:
        written_files.update(generated_files(step.output_folder))
    return sum(path.stat().st_size for path in written_files)


def _keep_source_reason(prepared: PreparedConversion, settings: OutputSettings) -> str | None:
    reasons = [
        reason
        for reason in prepared.keep_source_reasons
        if not (reason == OCR_REASON and settings.delete_source_after_ocr)
    ]
    return " and ".join(reasons) or None


def _delete_source(source: Path, output_paths: list[Path], use_recycle_bin: bool) -> None:
    outputs_missing = not output_paths or any(
        is_same_path(path, source) or not path.is_file() for path in output_paths
    )
    if outputs_missing:
        raise OSError("outputs are missing, so the source was kept")
    if use_recycle_bin:
        send2trash(str(source))
    else:
        source.unlink()


def _choose_bflix_conversion(
    request: JobRequest,
    context: JobContext,
    on_progress: ProgressCallback,
    cancel_event: threading.Event,
    result: JobResult,
) -> PreparedConversion | None:
    """Run the Bflix decision and size check; None when the job ends there."""
    try:
        choice = choose_bflix_conversion(
            context.tools,
            request.media_info,
            request.encode_settings,
            context.gpu_encoders,
            context.available_encoders,
            on_progress,
            cancel_event,
            context.ocr_tools,
        )
    except (PlanError, SizeCheckError, SubtitleOcrError) as exc:
        result.error = str(exc)
        return None
    result.outcome = choice.outcome
    result.cancelled = choice.cancelled
    result.skipped_reason = choice.skip_reason
    if choice.cancelled or choice.skip_reason:
        return None
    return choice


def _read_subtitles_before_conversion(
    request: JobRequest,
    context: JobContext,
    on_progress: ProgressCallback,
    cancel_event: threading.Event,
    result: JobResult,
) -> PreparedConversion | None:
    """Read the image subtitles a conversion turns into text; None when the job ends there."""
    try:
        plan = request.plan_conversion(context)
    except PlanError as exc:
        result.error = str(exc)
        return None
    streams = plan.subtitles_read_with_ocr
    if not streams or context.ocr_tools is None:
        return PreparedConversion()
    on_progress(0.0, READING_SUBTITLES_LABEL)
    try:
        read = read_image_subtitles_into_new_folder(
            context.tools,
            context.ocr_tools,
            request.media_info,
            streams,
            lambda fraction: on_progress(fraction * OCR_PROGRESS_WEIGHT, READING_SUBTITLES_LABEL),
            cancel_event,
        )
    except SubtitleOcrError as exc:
        result.error = str(exc)
        return None
    if read is None:
        result.cancelled = True
        return None
    ocr_folder, ocr_files = read
    return PreparedConversion(
        request.plan_conversion(context, ocr_files),
        keep_source_reasons=(OCR_REASON,),
        progress_used=OCR_PROGRESS_WEIGHT,
        ocr_folder=ocr_folder,
    )


def run_job(
    request: JobRequest,
    context: JobContext,
    on_progress: ProgressCallback,
    cancel_event: threading.Event,
) -> JobResult:
    result = JobResult()
    if request.uses_bflix:
        prepared = _choose_bflix_conversion(request, context, on_progress, cancel_event, result)
    elif request.converts:
        prepared = _read_subtitles_before_conversion(
            request, context, on_progress, cancel_event, result
        )
    else:
        prepared = PreparedConversion()
    if prepared is None:
        return result
    try:
        _run_steps(request, context, on_progress, cancel_event, prepared, result)
    finally:
        if prepared.ocr_folder is not None:
            shutil.rmtree(prepared.ocr_folder, ignore_errors=True)
    return result


def _prepare_working_folder(step: _FFmpegStep) -> None:
    if step.working_folder is not None:
        step.working_folder.mkdir(parents=True, exist_ok=True)
        exclude_from_indexing(step.working_folder)


def _failed_to_replace_manifest(step: _FFmpegStep, run_result: FFmpegRunResult) -> bool:
    return (
        step.working_folder is not None
        and not run_result.succeeded
        and not run_result.cancelled
        and _MANIFEST_REPLACE_FAILED in run_result.error_output
    )


def _run_step(
    step: _FFmpegStep,
    on_progress: Callable[[FFmpegProgress], None],
    cancel_event: threading.Event,
    warnings: list[str],
) -> FFmpegRunResult:
    """Run the step's FFmpeg, starting a DASH export again if its manifest couldn't be replaced.

    FFmpeg stops when it can't replace its manifest, which happens when another program,
    such as a virus scanner, has it open for a moment.
    """
    _prepare_working_folder(step)
    run_result = run_ffmpeg(step.args, on_progress, cancel_event)
    for _ in range(_DASH_RESTARTS):
        if not _failed_to_replace_manifest(step, run_result):
            break
        warnings.append(
            "FFmpeg could not replace its manifest because another program had it open, "
            "so the export was started again"
        )
        _delete_partial_outputs(step)
        _prepare_working_folder(step)
        run_result = run_ffmpeg(step.args, on_progress, cancel_event)
    return run_result


def _run_steps(
    request: JobRequest,
    context: JobContext,
    on_progress: ProgressCallback,
    cancel_event: threading.Event,
    prepared: PreparedConversion,
    result: JobResult,
) -> None:
    try:
        steps = _plan_steps(
            request,
            context,
            result.warnings,
            prepared.plan,
            1.0 - prepared.progress_used,
        )
    except PlanError as exc:
        result.error = str(exc)
        return
    if not steps:
        result.error = "No tracks selected to extract"
        return

    duration = request.media_info.duration
    completed_weight = prepared.progress_used
    for step in steps:
        for path in step.output_paths:
            path.parent.mkdir(parents=True, exist_ok=True)

        def report_step_progress(
            progress: FFmpegProgress,
            step: _FFmpegStep = step,
            weight_before_step: float = completed_weight,
        ) -> None:
            step_fraction = min(1.0, progress.seconds / duration) if duration else 0.0
            fps_text = f" · {progress.fps:.0f} fps" if progress.fps else ""
            speed_text = f" · {progress.speed:.2f}×" if progress.speed else ""
            on_progress(
                weight_before_step + step.progress_weight * step_fraction,
                f"{step.label}{fps_text}{speed_text}",
            )

        on_progress(completed_weight, step.label)
        step_started_at = time.monotonic()
        run_result = _run_step(step, report_step_progress, cancel_event, result.warnings)
        if not run_result.succeeded:
            _delete_partial_outputs(step)
            result.cancelled = run_result.cancelled
            if not run_result.cancelled:
                result.error = run_result.last_error_line()
            result.ffmpeg_error_output = run_result.error_output
            return
        if step.encoded_video is not None and duration:
            result.encode_measurement = EncodeMeasurement(
                step.encoded_video,
                output_pixels(step.encoded_video, duration),
                time.monotonic() - step_started_at,
            )
        if step.finish is not None and (problem := step.finish()):
            _delete_partial_outputs(step)
            result.error = problem
            return
        try:
            _publish_working_folder(step)
        except OSError as exc:
            result.error = f"Could not put the new output in place: {exc}"
            return
        result.output_paths.extend(step.output_paths)
        result.output_size += _size_on_disk(step)
        completed_weight += step.progress_weight

    if prepared.checks_output_size and prepared.plan is not None:
        conversion_outputs = steps[-1].output_paths
        warning = output_size_warning(
            context.tools, request.media_info, prepared.plan, conversion_outputs
        )
        if warning:
            result.warnings.append(warning)
    on_progress(1.0, "Done")
    keep_source_reason = _keep_source_reason(prepared, request.output_settings)
    if request.output_settings.delete_source and keep_source_reason:
        result.source_kept_reason = keep_source_reason
        result.warnings.append(f"The source file was kept because {result.source_kept_reason}")
    elif request.output_settings.delete_source:
        try:
            _delete_source(
                request.media_info.path,
                result.output_paths,
                request.output_settings.use_recycle_bin,
            )
            result.source_deleted = True
        except OSError as exc:
            result.warnings.append(f"Could not delete the source file: {exc}")
