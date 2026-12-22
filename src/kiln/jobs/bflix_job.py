"""The steps the Bflix preset adds to a job: the per-file decision and the size check."""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from kiln.conversion.bflix import (
    ALREADY_FINE,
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
from kiln.settings import EncodeSettings

CHECKING_SIZE_LABEL = "Checking size"
LEFT_OUT_TRACKS_REASON = "some tracks were left out"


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


def _index_comes_first(path: Path) -> bool:
    try:
        return index_comes_first(path)
    except (OSError, ValueError):
        return False


def _size_check_weight(duration: float) -> float:
    checked = sampled_seconds(duration)
    return checked / (checked + duration)


def choose_bflix_conversion(
    tools: FFmpegTools,
    media_info: MediaInfo,
    settings: EncodeSettings,
    gpu_encoders: frozenset[str],
    available_encoders: frozenset[str] | None,
    on_progress: Callable[[float, str], None],
    cancel_event: threading.Event,
) -> BflixChoice:
    """Decide, size-check playable video, and return the conversion to run.

    Raises PlanError when no plan is possible and SizeCheckError when the check fails.
    """
    decision = decide(media_info, settings)
    if decision.skip_reason:
        return BflixChoice(skip_reason=decision.skip_reason)
    keep_source_reason = LEFT_OUT_TRACKS_REASON if decision.left_out else None

    def plan(encodes_video: bool) -> ConversionPlan:
        return plan_bflix_conversion(
            media_info, settings, decision, encodes_video, gpu_encoders, available_encoders
        )

    if decision.video is VideoAction.ENCODE:
        return BflixChoice(
            plan(True),
            outcome=f"Encoded video to AV1: {decision.encode_reason}",
            keep_source_reason=keep_source_reason,
            checks_output_size=True,
        )
    if decision.video is VideoAction.NO_VIDEO or not media_info.duration:
        return BflixChoice(plan(False), keep_source_reason=keep_source_reason)

    weight = _size_check_weight(media_info.duration)
    on_progress(0.0, CHECKING_SIZE_LABEL)
    check = run_size_check(
        tools,
        media_info,
        plan(True),
        lambda fraction: on_progress(fraction * weight, CHECKING_SIZE_LABEL),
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
    return BflixChoice(
        plan(encodes_video),
        outcome=outcome,
        keep_source_reason=keep_source_reason,
        progress_used=weight,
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
