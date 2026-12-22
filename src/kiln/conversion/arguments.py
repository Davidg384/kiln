"""Spelling a conversion plan as an FFmpeg argument list."""

from pathlib import Path

from kiln.conversion.codecs import APPLE_CONTAINERS
from kiln.conversion.dash import dash_muxer_args, keyframe_interval, subtitle_files
from kiln.conversion.plan import AudioPlan, ConversionPlan, SubtitlePlan, VideoPlan
from kiln.ffmpeg.probe import MediaInfo, StreamInfo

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


def _stream_map_args(streams: list[StreamInfo]) -> list[str]:
    args = []
    for stream in streams:
        args += ["-map", f"0:{stream.index}"]
    return [*args, "-map_metadata", "0", "-map_chapters", "0"]


def _text_file_inputs(plan: ConversionPlan) -> list[Path]:
    return [subtitle.text_file for subtitle in plan.subtitles if subtitle.text_file is not None]


def _subtitle_map_args(subtitle_plans: list[SubtitlePlan]) -> list[str]:
    """Map each subtitle, taking those read into text files from the inputs after the source."""
    args = []
    text_file_input = 1
    for output_index, subtitle in enumerate(subtitle_plans):
        if subtitle.text_file is None:
            args += ["-map", f"0:{subtitle.stream.index}"]
            continue
        args += ["-map", f"{text_file_input}:0"]
        text_file_input += 1
        stream = subtitle.stream
        args += [f"-metadata:s:s:{output_index}", f"language={stream.language or 'und'}"]
        if stream.title:
            args += [f"-metadata:s:s:{output_index}", f"title={stream.title}"]
        dispositions = [
            name
            for name, is_set in (("default", stream.is_default), ("forced", stream.is_forced))
            if is_set
        ]
        args += [f"-disposition:s:{output_index}", "+".join(dispositions) or "0"]
    return args


def _audio_and_video_streams(plan: ConversionPlan) -> list[StreamInfo]:
    return [
        *([plan.video.stream] if plan.video else []),
        *(audio.stream for audio in plan.audio),
    ]


def _single_file_output_args(plan: ConversionPlan, output_path: Path) -> list[str]:
    args = _stream_map_args(_audio_and_video_streams(plan))
    args += _subtitle_map_args(plan.subtitles)
    args += _video_codec_args(plan.video, plan.container.key) if plan.video else ["-vn"]
    args += _audio_codec_args(plan.audio)
    args += _subtitle_codec_args(plan.subtitles)
    args += list(plan.container.extra_args)
    if plan.container.muxer:
        args += ["-f", plan.container.muxer]
    return [*args, str(output_path)]


def _dash_video_args(video: VideoPlan, container_key: str) -> list[str]:
    args = _video_codec_args(video, container_key)
    if video.encoder:
        args += ["-g", str(keyframe_interval(video.fps))]
    return args


def _dash_output_args(plan: ConversionPlan, manifest_path: Path) -> list[str]:
    args = _stream_map_args(_audio_and_video_streams(plan))
    args += _dash_video_args(plan.video, plan.container.key) if plan.video else ["-vn"]
    args += _audio_codec_args(plan.audio)
    # FFmpeg finds the segment folder by searching the manifest path for "/".
    args += ["-sn", *dash_muxer_args(plan), "-f", "dash", manifest_path.as_posix()]
    for subtitle_file in subtitle_files(plan):
        if subtitle_file.text_file is not None:
            continue
        subtitle_path = manifest_path.parent / subtitle_file.name
        args += ["-map", f"0:{subtitle_file.stream_index}", "-c:s", subtitle_file.codec]
        args += [str(subtitle_path)]
    return args


def _input_args(ffmpeg_path: str, plan: ConversionPlan) -> list[str]:
    args = [ffmpeg_path, *COMMON_FFMPEG_ARGS]
    if plan.uses_gpu:
        args += ["-hwaccel", "cuda"]
    return args


def build_video_sample_args(
    ffmpeg_path: str,
    media_info: MediaInfo,
    plan: ConversionPlan,
    start: float,
    seconds: float,
    output_path: Path,
) -> list[str]:
    """Arguments that encode ``seconds`` of the plan's video from ``start``, without audio."""
    video = plan.video
    assert video is not None
    if plan.container.is_dash:
        video_args = _dash_video_args(video, plan.container.key)
    else:
        video_args = _video_codec_args(video, plan.container.key)
    return [
        *_input_args(ffmpeg_path, plan),
        *("-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(media_info.path)),
        *("-map", f"0:{video.stream.index}", "-an", "-sn", "-dn"),
        *video_args,
        *("-f", "mp4", str(output_path)),
    ]


def build_conversion_args(
    ffmpeg_path: str, media_info: MediaInfo, plan: ConversionPlan, output_path: Path
) -> list[str]:
    """Arguments for one conversion; for DASH, ``output_path`` is the manifest."""
    args = [*_input_args(ffmpeg_path, plan), "-i", str(media_info.path)]
    if plan.container.is_dash:
        return args + _dash_output_args(plan, output_path)
    for text_file in _text_file_inputs(plan):
        args += ["-i", str(text_file)]
    return args + _single_file_output_args(plan, output_path)
