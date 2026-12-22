"""Saving the tracks of a file as separate files without re-encoding them."""

from dataclasses import dataclass
from pathlib import Path

from kiln.conversion.arguments import COMMON_FFMPEG_ARGS
from kiln.ffmpeg.probe import MediaInfo, StreamInfo

EXTRACTABLE_STREAM_KINDS = frozenset({"video", "audio", "subtitle"})

_STREAM_COPY_ARGS = ("-c", "copy")
_VIDEO_TRACK_EXTENSIONS = {"h264": ".mp4", "hevc": ".mp4", "av1": ".mp4", "vp9": ".webm"}
_AUDIO_TRACK_EXTENSIONS = {
    "aac": ".m4a",
    "alac": ".m4a",
    "ac3": ".ac3",
    "eac3": ".eac3",
    "dts": ".dts",
    "truehd": ".thd",
    "flac": ".flac",
    "opus": ".opus",
    "vorbis": ".ogg",
    "mp3": ".mp3",
}
_SUBTITLE_TRACK_EXTENSIONS = {
    "subrip": ".srt",
    "mov_text": ".srt",
    "ass": ".ass",
    "ssa": ".ssa",
    "webvtt": ".vtt",
    "hdmv_pgs_subtitle": ".sup",
}


@dataclass(frozen=True)
class TrackOutput:
    stream: StreamInfo
    path: Path
    codec_args: tuple[str, ...]


def default_extraction_streams(media_info: MediaInfo, include_subtitles: bool) -> list[StreamInfo]:
    kinds = EXTRACTABLE_STREAM_KINDS if include_subtitles else {"video", "audio"}
    return [
        stream
        for stream in media_info.streams
        if stream.kind in kinds and not stream.is_attached_pic
    ]


def _track_extension_and_codec_args(stream: StreamInfo) -> tuple[str, tuple[str, ...]]:
    if stream.kind == "video":
        return _VIDEO_TRACK_EXTENSIONS.get(stream.codec, ".mkv"), _STREAM_COPY_ARGS
    if stream.kind == "audio":
        if stream.codec.startswith("pcm_"):
            return ".wav", _STREAM_COPY_ARGS
        return _AUDIO_TRACK_EXTENSIONS.get(stream.codec, ".mka"), _STREAM_COPY_ARGS
    if stream.codec == "mov_text":
        return ".srt", ("-c", "srt")
    return _SUBTITLE_TRACK_EXTENSIONS.get(stream.codec, ".mks"), _STREAM_COPY_ARGS


def plan_track_outputs(
    media_info: MediaInfo, streams: list[StreamInfo], directory: Path
) -> list[TrackOutput]:
    outputs = []
    for stream in streams:
        extension, codec_args = _track_extension_and_codec_args(stream)
        language_part = f".{stream.language}" if stream.language else ""
        file_name = (
            f"{media_info.path.stem}.{stream.index:02d}.{stream.kind}{language_part}{extension}"
        )
        outputs.append(TrackOutput(stream, directory / file_name, codec_args))
    return outputs


def build_extraction_args(
    ffmpeg_path: str, media_info: MediaInfo, outputs: list[TrackOutput]
) -> list[str]:
    args = [ffmpeg_path, *COMMON_FFMPEG_ARGS, "-i", str(media_info.path)]
    for output in outputs:
        args += ["-map", f"0:{output.stream.index}", *output.codec_args, str(output.path)]
    return args
