"""Encoding short samples of a video to see whether re-encoding it saves enough space."""

import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from kiln.conversion.arguments import build_video_sample_args
from kiln.conversion.bflix import SizeCheck, sample_windows
from kiln.conversion.plan import ConversionPlan
from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.probe import MediaInfo, ProbeError, video_packet_bytes
from kiln.ffmpeg.process import FFmpegProgress, run_ffmpeg

_SAMPLE_FOLDER_PREFIX = "kiln-size-check-"


class SizeCheckError(Exception):
    pass


def sampled_seconds(duration: float) -> float:
    return sum(window.seconds for window in sample_windows(duration))


def run_size_check(
    tools: FFmpegTools,
    media_info: MediaInfo,
    encoding_plan: ConversionPlan,
    on_progress: Callable[[float], None],
    cancel_event: threading.Event,
) -> SizeCheck | None:
    """Compare the video bytes of samples encoded with ``encoding_plan`` with the source's.

    Returns None when cancelled. The samples are deleted either way.
    """
    assert encoding_plan.video is not None
    source_stream = encoding_plan.video.stream
    windows = sample_windows(media_info.duration)
    sample_folder = Path(tempfile.mkdtemp(prefix=_SAMPLE_FOLDER_PREFIX))
    sample_bytes = source_bytes = 0
    try:
        for number, window in enumerate(windows):
            sample_path = sample_folder / f"sample-{number}.mp4"
            args = build_video_sample_args(
                tools.ffmpeg_path,
                media_info,
                encoding_plan,
                window.start,
                window.seconds,
                sample_path,
            )

            def report(
                progress: FFmpegProgress, number: int = number, seconds: float = window.seconds
            ) -> None:
                sample_fraction = min(1.0, progress.seconds / seconds) if seconds else 0.0
                on_progress((number + sample_fraction) / len(windows))

            run_result = run_ffmpeg(args, report, cancel_event)
            if run_result.cancelled:
                return None
            if not run_result.succeeded:
                lines = run_result.error_output.strip().splitlines() or ["FFmpeg failed"]
                raise SizeCheckError(f"Could not encode a size check sample: {lines[-1]}")
            start = media_info.start_time + window.start
            sample_bytes += video_packet_bytes(tools.ffprobe_path, sample_path, 0)
            source_bytes += video_packet_bytes(
                tools.ffprobe_path,
                media_info.path,
                source_stream.index,
                (start, start + window.seconds),
            )
    except ProbeError as exc:
        raise SizeCheckError(f"Could not measure the size check samples: {exc}") from exc
    finally:
        shutil.rmtree(sample_folder, ignore_errors=True)
    return SizeCheck(sample_bytes, source_bytes)
