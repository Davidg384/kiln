"""Deciding how one file is converted, independent of how the FFmpeg command is spelled."""

from dataclasses import dataclass, field

from kiln.core.codecs import (
    AUDIO_CODECS,
    CONTAINERS,
    ENCODERS,
    TEXT_SUBTITLE_CODECS,
    VIDEO_CODECS,
    AudioCodec,
    Container,
    EncoderProfile,
    VideoCodec,
)
from kiln.core.media_info import MediaInfo, StreamInfo
from kiln.core.settings import EncodeSettings


class PlanError(Exception):
    pass


@dataclass(frozen=True)
class VideoPlan:
    stream: StreamInfo
    codec: VideoCodec
    encoder: EncoderProfile | None
    quality: int | None
    speed: str | None
    width: int
    height: int
    fps: float
    pix_fmt: str | None
    filters: tuple[str, ...]


@dataclass(frozen=True)
class AudioPlan:
    stream: StreamInfo
    codec: AudioCodec | None
    bit_rate: int | None

    @property
    def is_copy(self) -> bool:
        return self.codec is None


@dataclass(frozen=True)
class SubtitlePlan:
    stream: StreamInfo
    codec: str


@dataclass
class ConversionPlan:
    container: Container
    video: VideoPlan | None
    audio: list[AudioPlan]
    subtitles: list[SubtitlePlan]
    warnings: list[str] = field(default_factory=list)

    @property
    def uses_gpu(self) -> bool:
        return bool(self.video and self.video.encoder and self.video.encoder.is_gpu)


def resolve_encoder(
    codec: VideoCodec, gpu_encoders: frozenset[str], available: frozenset[str] | None
) -> EncoderProfile | None:
    if codec.is_copy:
        return None
    if codec.gpu_encoder and codec.gpu_encoder in gpu_encoders:
        return ENCODERS[codec.gpu_encoder]
    if codec.cpu_encoder and (available is None or codec.cpu_encoder in available):
        return ENCODERS[codec.cpu_encoder]
    raise PlanError(f"The {codec.cpu_encoder} encoder is not available in this FFmpeg build")


def _even(value: float) -> int:
    return max(2, round(value / 2) * 2)


def _scaled_size(stream: StreamInfo, resolution: str) -> tuple[int, int, str | None]:
    width, height = stream.display_size
    if resolution == "source" or not width or not height:
        return width, height, None
    target = int(resolution)
    if min(width, height) <= target:
        return width, height, None
    if width >= height:
        return _even(width * target / height), target, f"scale=-2:{target}"
    return target, _even(height * target / width), f"scale={target}:-2"


def _plan_video(
    info: MediaInfo,
    settings: EncodeSettings,
    container: Container,
    gpu_encoders: frozenset[str],
    available: frozenset[str] | None,
    warnings: list[str],
) -> VideoPlan | None:
    stream = info.video
    if stream is None:
        return None
    codec = VIDEO_CODECS[settings.video_codec]
    width, height = stream.display_size

    if codec.is_copy:
        if not container.accepts_video(stream.codec):
            raise PlanError(
                f"{container.label} cannot hold {stream.codec} video. "
                "Pick a video codec to re-encode instead of Copy."
            )
        if settings.resolution != "source" or settings.frame_rate != "source":
            warnings.append("Resolution and frame-rate changes are ignored when copying video.")
        return VideoPlan(stream, codec, None, None, None, width, height, stream.fps, None, ())

    if settings.use_gpu and gpu_encoders and not codec.gpu_encoder:
        warnings.append(f"{codec.label} has no NVIDIA encoder; encoding on the CPU.")
    encoder = resolve_encoder(codec, gpu_encoders if settings.use_gpu else frozenset(), available)
    assert encoder is not None

    width, height, scale_filter = _scaled_size(stream, settings.resolution)
    filters = [scale_filter] if scale_filter else []
    fps = stream.fps
    if settings.frame_rate != "source":
        target_fps = float(settings.frame_rate)
        if not fps or fps > target_fps + 0.01:
            fps = target_fps
            filters.append(f"fps={settings.frame_rate}")

    ten_bit = settings.preserve_10bit and stream.is_10bit and encoder.pix_fmt_10bit
    pix_fmt = encoder.pix_fmt_10bit if ten_bit else encoder.pix_fmt_8bit
    return VideoPlan(
        stream=stream,
        codec=codec,
        encoder=encoder,
        quality=encoder.quality_value(settings.compression),
        speed=encoder.speed_value(settings.speed),
        width=width,
        height=height,
        fps=fps,
        pix_fmt=pix_fmt,
        filters=tuple(filters),
    )


def _audio_target(
    settings: EncodeSettings, container: Container, source: StreamInfo, warnings: list[str]
) -> AudioCodec | None:
    default = AUDIO_CODECS[container.default_audio]
    key = settings.audio_codec
    if key == "copy":
        if container.accepts_audio(source.codec):
            return None
        warnings.append(
            f"{container.label} cannot hold {source.codec} audio; re-encoding to {default.label}."
        )
        return default
    if key == "auto":
        return default
    codec = AUDIO_CODECS[key]
    if not container.accepts_audio(codec.family):
        warnings.append(f"{container.label} cannot hold {codec.label}; using {default.label}.")
        return default
    return codec


def _plan_audio(
    info: MediaInfo, settings: EncodeSettings, container: Container, warnings: list[str]
) -> list[AudioPlan]:
    streams = info.audio_streams
    if settings.audio_codec == "none" or not streams:
        return []
    if not settings.keep_all_audio:
        streams = [next((s for s in streams if s.is_default), streams[0])]
    plans = []
    for stream in streams:
        codec = _audio_target(settings, container, stream, warnings)
        if codec is None:
            plans.append(AudioPlan(stream, None, stream.bit_rate))
        elif codec.uses_bitrate:
            bit_rate = codec.bitrate_for(settings.audio_bitrate_kbps, stream.channels)
            plans.append(AudioPlan(stream, codec, bit_rate))
        else:
            plans.append(AudioPlan(stream, codec, None))
    return plans


def _plan_subtitles(
    info: MediaInfo, settings: EncodeSettings, container: Container, warnings: list[str]
) -> list[SubtitlePlan]:
    streams = info.subtitle_streams
    if not settings.keep_subtitles or not streams:
        return []
    if container.text_subtitle_codec is None:
        warnings.append(f"{container.label} cannot hold subtitles; they were left out.")
        return []
    plans = []
    skipped = 0
    for stream in streams:
        is_text = stream.codec in TEXT_SUBTITLE_CODECS
        if container.keeps_image_subtitles:
            plans.append(SubtitlePlan(stream, "srt" if stream.codec == "mov_text" else "copy"))
        elif is_text:
            target = container.text_subtitle_codec
            plans.append(SubtitlePlan(stream, "copy" if stream.codec == target else target))
        else:
            skipped += 1
    if skipped:
        warnings.append(
            f"{skipped} image-based subtitle track(s) cannot be stored in "
            f"{container.label} and were left out."
        )
    return plans


def plan_conversion(
    info: MediaInfo,
    settings: EncodeSettings,
    gpu_encoders: frozenset[str] = frozenset(),
    available: frozenset[str] | None = None,
) -> ConversionPlan:
    """Work out streams, encoders and filters; ``available`` limits CPU encoders when known."""
    container = CONTAINERS[settings.container]
    warnings: list[str] = []
    video = _plan_video(info, settings, container, gpu_encoders, available, warnings)
    audio = _plan_audio(info, settings, container, warnings)
    subtitles = _plan_subtitles(info, settings, container, warnings)
    if video is None and not audio:
        raise PlanError("Nothing to convert: the file has no usable video or audio streams")
    return ConversionPlan(container, video, audio, subtitles, warnings)
