"""The job step that reads image subtitle tracks as WebVTT files with OCR."""

import threading
from collections.abc import Callable
from pathlib import Path

from kiln.conversion.track_extraction import build_extraction_args
from kiln.ffmpeg.executables import FFmpegTools
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.ffmpeg.process import run_ffmpeg
from kiln.ocr.recognition import build_seconv_args, run_seconv, tidy_webvtt, track_copy
from kiln.ocr.tools import OcrTools

READING_SUBTITLES_LABEL = "Reading subtitles (OCR)"
_COPY_PROGRESS_SHARE = 0.1


class SubtitleOcrError(Exception):
    pass


def _track_name(stream: StreamInfo) -> str:
    return f"#{stream.index} {stream.language or 'und'}"


def _copy_tracks(
    tools: FFmpegTools,
    media_info: MediaInfo,
    streams: list[StreamInfo],
    folder: Path,
    cancel_event: threading.Event,
) -> dict[int, Path] | None:
    outputs = [track_copy(stream, folder) for stream in streams]
    args = build_extraction_args(tools.ffmpeg_path, media_info, outputs)
    result = run_ffmpeg(args, lambda _progress: None, cancel_event)
    if result.cancelled:
        return None
    if not result.succeeded:
        raise SubtitleOcrError(
            f"Could not copy the image subtitles for OCR: {result.last_error_line()}"
        )
    return {output.stream.index: output.path for output in outputs}


def read_image_subtitles(
    tools: FFmpegTools,
    ocr_tools: OcrTools,
    media_info: MediaInfo,
    streams: list[StreamInfo],
    folder: Path,
    on_progress: Callable[[float], None],
    cancel_event: threading.Event,
) -> dict[int, Path] | None:
    """Read each image subtitle track into a WebVTT file in ``folder``, by stream index.

    Returns None when cancelled and raises SubtitleOcrError when a track can't be read.
    """
    track_files = _copy_tracks(tools, media_info, streams, folder, cancel_event)
    if track_files is None:
        return None
    on_progress(_COPY_PROGRESS_SHARE)
    text_files = {}
    share = (1.0 - _COPY_PROGRESS_SHARE) / len(streams)
    for number, stream in enumerate(streams):
        start = _COPY_PROGRESS_SHARE + number * share
        text_file = folder / f"subtitle-{stream.index}.vtt"
        args = build_seconv_args(ocr_tools, track_files[stream.index], stream.language, text_file)
        result = run_seconv(
            ocr_tools,
            args,
            lambda fraction, start=start: on_progress(start + fraction * share),
            cancel_event,
        )
        if result.cancelled:
            return None
        if not result.succeeded or not text_file.is_file():
            raise SubtitleOcrError(
                f"Could not read subtitle {_track_name(stream)} with OCR: {result.problem()}"
            )
        try:
            tidy_webvtt(text_file)
        except (OSError, ValueError) as exc:
            raise SubtitleOcrError(
                f"Could not read subtitle {_track_name(stream)} with OCR: {exc}"
            ) from exc
        text_files[stream.index] = text_file
    on_progress(1.0)
    return text_files
