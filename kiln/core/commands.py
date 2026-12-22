"""Spelling conversion plans and track extractions as FFmpeg argument lists."""

from dataclasses import dataclass
from pathlib import Path

from kiln.core.codecs import APPLE_CONTAINERS
from kiln.core.media_info import MediaInfo, StreamInfo
from kiln.core.plan import ConversionPlan, VideoPlan

_COMMON_ARGS = ("-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1")


def _video_args(video: VideoPlan, container_key: str) -> list[str]:
    encoder = video.encoder
    if encoder is None:
        args = ["-c:v", "copy"]
    else:
        args = ["-c:v", encoder.name, encoder.quality_flag, str(video.quality)]
        if encoder.speed_flag and video.speed:
            args += [encoder.speed_flag, video.speed]
        args += list(encoder.extra_args)
        if video.pix_fmt:
            args += ["-pix_fmt", video.pix_fmt]
        if video.filters:
            args += ["-vf", ",".join(video.filters)]
    family = video.codec.family or video.stream.codec
    if family == "hevc" and container_key in APPLE_CONTAINERS:
        args += ["-tag:v", "hvc1"]
    if family == "mpeg4" and container_key == "avi":
        args += ["-tag:v", "XVID"]
    return args


def build_conversion_args(
    ffmpeg: str, info: MediaInfo, plan: ConversionPlan, output: Path
) -> list[str]:
    args = [ffmpeg, *_COMMON_ARGS]
    if plan.uses_gpu:
        args += ["-hwaccel", "cuda"]
    args += ["-i", str(info.path)]

    if plan.video:
        args += ["-map", f"0:{plan.video.stream.index}"]
    for audio in plan.audio:
        args += ["-map", f"0:{audio.stream.index}"]
    for subtitle in plan.subtitles:
        args += ["-map", f"0:{subtitle.stream.index}"]
    args += ["-map_metadata", "0", "-map_chapters", "0"]

    if plan.video:
        args += _video_args(plan.video, plan.container.key)
    else:
        args += ["-vn"]

    if not plan.audio:
        args += ["-an"]
    for i, audio in enumerate(plan.audio):
        if audio.codec is None:
            args += [f"-c:a:{i}", "copy"]
            continue
        args += [f"-c:a:{i}", audio.codec.encoder or ""]
        if audio.bit_rate:
            args += [f"-b:a:{i}", str(audio.bit_rate)]
        if audio.codec.channel_layouts:
            args += [f"-filter:a:{i}", f"aformat=channel_layouts={audio.codec.channel_layouts}"]

    if not plan.subtitles:
        args += ["-sn"]
    for i, subtitle in enumerate(plan.subtitles):
        args += [f"-c:s:{i}", subtitle.codec]

    args += list(plan.container.extra_args)
    if plan.container.muxer:
        args += ["-f", plan.container.muxer]
    args.append(str(output))
    return args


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


def default_extract_streams(info: MediaInfo, include_subtitles: bool) -> list[StreamInfo]:
    kinds = {"video", "audio", "subtitle"} if include_subtitles else {"video", "audio"}
    return [s for s in info.streams if s.kind in kinds and not s.is_attached_pic]


def _track_extension(stream: StreamInfo) -> tuple[str, tuple[str, ...]]:
    if stream.kind == "video":
        return _VIDEO_TRACK_EXTENSIONS.get(stream.codec, ".mkv"), ("-c", "copy")
    if stream.kind == "audio":
        if stream.codec.startswith("pcm_"):
            return ".wav", ("-c", "copy")
        return _AUDIO_TRACK_EXTENSIONS.get(stream.codec, ".mka"), ("-c", "copy")
    if stream.codec == "mov_text":
        return ".srt", ("-c", "srt")
    return _SUBTITLE_TRACK_EXTENSIONS.get(stream.codec, ".mks"), ("-c", "copy")


def plan_track_outputs(
    info: MediaInfo, streams: list[StreamInfo], directory: Path
) -> list[TrackOutput]:
    outputs = []
    for stream in streams:
        extension, codec_args = _track_extension(stream)
        language = f".{stream.language}" if stream.language else ""
        name = f"{info.path.stem}.{stream.index:02d}.{stream.kind}{language}{extension}"
        outputs.append(TrackOutput(stream, directory / name, codec_args))
    return outputs


def build_extraction_args(ffmpeg: str, info: MediaInfo, outputs: list[TrackOutput]) -> list[str]:
    args = [ffmpeg, *_COMMON_ARGS, "-i", str(info.path)]
    for output in outputs:
        args += ["-map", f"0:{output.stream.index}", *output.codec_args, str(output.path)]
    return args
