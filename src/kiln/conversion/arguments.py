"""Spelling a conversion plan as an FFmpeg argument list."""

from pathlib import Path

from kiln.conversion.codecs import APPLE_CONTAINERS
from kiln.conversion.plan import AudioPlan, ConversionPlan, SubtitlePlan, VideoPlan
from kiln.ffmpeg.probe import MediaInfo

COMMON_FFMPEG_ARGS = (
    "-hide_banner",
    "-nostdin",
    "-y",
    "-loglevel",
    "error",
    "-progress",
    "pipe:1",
)


def _video_codec_args(video: VideoPlan, container_key: str) -> list[str]:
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


def _audio_codec_args(audio_plans: list[AudioPlan]) -> list[str]:
    if not audio_plans:
        return ["-an"]
    args = []
    for output_index, audio in enumerate(audio_plans):
        if audio.codec is None:
            args += [f"-c:a:{output_index}", "copy"]
            continue
        args += [f"-c:a:{output_index}", audio.codec.encoder or ""]
        if audio.bit_rate:
            args += [f"-b:a:{output_index}", str(audio.bit_rate)]
        if audio.codec.channel_layouts:
            channel_filter = f"aformat=channel_layouts={audio.codec.channel_layouts}"
            args += [f"-filter:a:{output_index}", channel_filter]
    return args


def _subtitle_codec_args(subtitle_plans: list[SubtitlePlan]) -> list[str]:
    if not subtitle_plans:
        return ["-sn"]
    args = []
    for output_index, subtitle in enumerate(subtitle_plans):
        args += [f"-c:s:{output_index}", subtitle.codec]
    return args


def _stream_map_args(plan: ConversionPlan) -> list[str]:
    mapped_streams = [
        *([plan.video.stream] if plan.video else []),
        *(audio.stream for audio in plan.audio),
        *(subtitle.stream for subtitle in plan.subtitles),
    ]
    args = []
    for stream in mapped_streams:
        args += ["-map", f"0:{stream.index}"]
    return [*args, "-map_metadata", "0", "-map_chapters", "0"]


def build_conversion_args(
    ffmpeg_path: str, media_info: MediaInfo, plan: ConversionPlan, output_path: Path
) -> list[str]:
    args = [ffmpeg_path, *COMMON_FFMPEG_ARGS]
    if plan.uses_gpu:
        args += ["-hwaccel", "cuda"]
    args += ["-i", str(media_info.path)]
    args += _stream_map_args(plan)
    args += _video_codec_args(plan.video, plan.container.key) if plan.video else ["-vn"]
    args += _audio_codec_args(plan.audio)
    args += _subtitle_codec_args(plan.subtitles)
    args += list(plan.container.extra_args)
    if plan.container.muxer:
        args += ["-f", plan.container.muxer]
    args.append(str(output_path))
    return args
