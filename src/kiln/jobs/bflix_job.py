"""The steps the Bflix preset adds to a job: the decision, the size check and OCR."""

import shutil
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kiln.conversion.bflix import (
    ALREADY_FINE,
    BflixDecision,
    VideoAction,
    decide,
    is_already_fine,
    larger_output_warning,
    plan_bflix_conversion,
)
from kiln.conversion.dash import MANIFEST_FILE_NAME
from kiln.conversion.mp4_boxes import index_comes_first
from kiln.conversion.plan import ConversionPlan
from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.probe import MediaInfo, ProbeError, video_packet_bytes
from kiln.jobs.size_check import run_size_check, sampled_seconds
from kiln.jobs.subtitle_ocr import READING_SUBTITLES_LABEL, read_image_subtitles
from kiln.ocr.tools import OcrTools
from kiln.settings import EncodeSettings

CHECKING_SIZE_LABEL = "Checking size"
LEFT_OUT_TRACKS_REASON = "some tracks were left out"
OCR_REASON = "subtitles were read with OCR, which can misread text"
_OCR_PROGRESS_WEIGHT = 0.15


@dataclass(frozen=True)
class BflixChoice:
    """How to convert one file, or why not to, once the size check has run."""

    plan: ConversionPlan | None = None
    skip_reason: str | None = None
    outcome: str | None = None
    keep_source_reason: str | None = None
    progress_used: float = 0.0
    cancelled: bool = False
    checks_output_size: bool = False
    ocr_folder: Path | None = None


def _index_comes_first(path: Path) -> bool:
    try:
        return index_comes_first(path)
    except (OSError, ValueError):
        return False


def _size_check_weight(duration: float) -> float:
    checked = sampled_seconds(duration)
    return checked / (checked + duration)


def _keep_source_reason(decision: BflixDecision) -> str | None:
    reasons = []
    if decision.left_out:
        reasons.append(LEFT_OUT_TRACKS_REASON)
    if decision.ocr_subtitles:
        reasons.append(OCR_REASON)
    return " and ".join(reasons) or None


def _read_with_ocr(
    tools: FFmpegTools,
    ocr_tools: OcrTools,
    media_info: MediaInfo,
    decision: BflixDecision,
    on_progress: Callable[[float], None],
    cancel_event: threading.Event,
) -> tuple[Path, dict[int, Path] | None]:
    folder = Path(tempfile.mkdtemp(prefix="kiln-ocr-"))
    try:
        text_files = read_image_subtitles(
            tools,
            ocr_tools,
            media_info,
            list(decision.ocr_subtitles),
            folder,
            on_progress,
            cancel_event,
        )
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return folder, text_files


def choose_bflix_conversion(
    tools: FFmpegTools,
    media_info: MediaInfo,
    settings: EncodeSettings,
    gpu_encoders: frozenset[str],
    available_encoders: frozenset[str] | None,
    on_progress: Callable[[float, str], None],
    cancel_event: threading.Event,
    ocr_tools: OcrTools | None = None,
) -> BflixChoice:
    """Decide, size-check playable video, read image subtitles, and return the conversion.

    Raises PlanError when no plan is possible, SizeCheckError when the check fails and
    SubtitleOcrError when an image subtitle can't be read. A choice with an ``ocr_folder``
    holds the subtitles read with OCR; the caller removes it once the conversion is done.
    """
    ocr_languages = ocr_tools.languages if ocr_tools else None
    decision = decide(media_info, settings, ocr_languages)
    if decision.skip_reason:
        return BflixChoice(skip_reason=decision.skip_reason)

    def plan(encodes_video: bool, ocr_files: dict[int, Path] | None = None) -> ConversionPlan:
        return plan_bflix_conversion(
            media_info,
            settings,
            decision,
            encodes_video,
            gpu_encoders,
            available_encoders,
            ocr_files,
        )

    outcome = None
    progress_used = 0.0
    if decision.video is VideoAction.ENCODE:
        encodes_video = True
        outcome = f"Encoded video to AV1: {decision.encode_reason}"
    elif decision.video is VideoAction.NO_VIDEO or not media_info.duration:
        encodes_video = False
    else:
        progress_used = _size_check_weight(media_info.duration)
        on_progress(0.0, CHECKING_SIZE_LABEL)
        check = run_size_check(
            tools,
            media_info,
            plan(True),
            lambda fraction: on_progress(fraction * progress_used, CHECKING_SIZE_LABEL),
            cancel_event,
        )
        if check is None:
            return BflixChoice(cancelled=True)
        encodes_video = check.is_worth_encoding(settings.bflix_min_saving_percent)
        outcome = check.outcome(encodes_video)
        if not encodes_video and is_already_fine(
            media_info, decision, _index_comes_first(media_info.path)
        ):
            return BflixChoice(skip_reason=ALREADY_FINE, outcome=outcome)
    checks_output_size = decision.video is VideoAction.ENCODE

    ocr_folder = None
    ocr_files = None
    if decision.ocr_subtitles and ocr_tools is not None:
        ocr_weight = (1.0 - progress_used) * _OCR_PROGRESS_WEIGHT
        ocr_start = progress_used
        on_progress(ocr_start, READING_SUBTITLES_LABEL)
        ocr_folder, ocr_files = _read_with_ocr(
            tools,
            ocr_tools,
            media_info,
            decision,
            lambda fraction: on_progress(
                ocr_start + fraction * ocr_weight, READING_SUBTITLES_LABEL
            ),
            cancel_event,
        )
        if ocr_files is None:
            shutil.rmtree(ocr_folder, ignore_errors=True)
            return BflixChoice(cancelled=True)
        progress_used += ocr_weight
    return BflixChoice(
        plan(encodes_video, ocr_files),
        outcome=outcome,
        keep_source_reason=_keep_source_reason(decision),
        progress_used=progress_used,
        checks_output_size=checks_output_size,
        ocr_folder=ocr_folder,
    )


def _output_video_file(plan: ConversionPlan, output_paths: list[Path]) -> Path:
    first_output = output_paths[0]
    if plan.container.is_dash and first_output.name == MANIFEST_FILE_NAME:
        return first_output.parent / "track-0.mp4"
    return first_output


def output_size_warning(
    tools: FFmpegTools, media_info: MediaInfo, plan: ConversionPlan, output_paths: list[Path]
) -> str | None:
    """A warning when the encoded video came out larger than the source's."""
    video = plan.video
    if video is None or video.encoder is None or not output_paths:
        return None
    try:
        source_bytes = video_packet_bytes(tools.ffprobe_path, media_info.path, video.stream.index)
        output_file = _output_video_file(plan, output_paths)
        output_bytes = video_packet_bytes(tools.ffprobe_path, output_file, 0)
    except ProbeError:
        return None
    return larger_output_warning(video.stream, source_bytes, output_bytes)
