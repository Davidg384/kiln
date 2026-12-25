"""Deciding how one file is converted, independent of how the FFmpeg command is spelled."""

from dataclasses import dataclass, field
from pathlib import Path

from kiln.conversion.codecs import (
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
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.ocr.tools import OCR_SUBTITLE_CODECS, can_read_with_ocr, missing_ocr_languages
from kiln.settings import EncodeSettings

_FRAME_RATE_TOLERANCE = 0.01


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
    text_file: Path | None = None  # A WebVTT file made without FFmpeg, such as by OCR.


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

    @property
    def subtitles_read_with_ocr(self) -> list[StreamInfo]:
        """The image subtitle tracks that become text, which OCR reads before the conversion."""
        if self.container.keeps_image_subtitles:
            return []
        return [
            subtitle.stream
            for subtitle in self.subtitles
            if subtitle.stream.codec not in TEXT_SUBTITLE_CODECS
        ]


def resolve_encoder(
    codec: VideoCodec,
    gpu_encoders: frozenset[str],
    available_encoders: frozenset[str] | None,
) -> EncoderProfile | None:
    if codec.is_copy:
        return None
    if codec.gpu_encoder and codec.gpu_encoder in gpu_encoders:
        return ENCODERS[codec.gpu_encoder]
    if codec.cpu_encoder and (
        available_encoders is None or codec.cpu_encoder in available_encoders
    ):
        return ENCODERS[codec.cpu_encoder]
    raise PlanError(f"The {codec.cpu_encoder} encoder is not available in this FFmpeg build")


def _round_to_even(value: float) -> int:
    return max(2, round(value / 2) * 2)


def _scaled_dimensions(stream: StreamInfo, resolution: str) -> tuple[int, int, str | None]:
    """Return the output width, height and scale filter, shrinking the shorter side only."""
    width, height = stream.display_size
    if resolution == "source" or not width or not height:
        return width, height, None
    target_short_side = int(resolution)
    if min(width, height) <= target_short_side:
        return width, height, None
    if width >= height:
        scaled_width = _round_to_even(width * target_short_side / height)
        return scaled_width, target_short_side, f"scale=-2:{target_short_side}"
    scaled_height = _round_to_even(height * target_short_side / width)
    return target_short_side, scaled_height, f"scale={target_short_side}:-2"


def _reduced_frame_rate(stream: StreamInfo, frame_rate: str) -> float | None:
    """The frame rate to cap ``stream`` at, or None when it is already at or below it."""
    if frame_rate == "source":
        return None
    target_fps = float(frame_rate)
    if stream.fps and stream.fps <= target_fps + _FRAME_RATE_TOLERANCE:
        return None
    return target_fps


def changes_size_or_frame_rate(stream: StreamInfo, settings: EncodeSettings) -> bool:
    """Whether encoding ``stream`` with ``settings`` would scale it down or cap its frame rate."""
    _, _, scale_filter = _scaled_dimensions(stream, settings.resolution)
    return scale_filter is not None or _reduced_frame_rate(stream, settings.frame_rate) is not None


def _plan_video_copy(
    stream: StreamInfo,
    codec: VideoCodec,
    settings: EncodeSettings,
    container: Container,
    warnings: list[str],
) -> VideoPlan:
    if not container.accepts_video(stream.codec):
        raise PlanError(
            f"{container.label} cannot hold {stream.codec} video. "
            "Pick a video codec to re-encode instead of Copy."
        )
    if settings.resolution != "source" or settings.frame_rate != "source":
        warnings.append("Resolution and frame-rate changes are ignored when copying video.")
    width, height = stream.display_size
    return VideoPlan(
        stream=stream,
        codec=codec,
        encoder=None,
        quality=None,
        speed=None,
        width=width,
        height=height,
        fps=stream.fps,
        pix_fmt=None,
        filters=(),
    )


def _plan_video(
    media_info: MediaInfo,
    settings: EncodeSettings,
    container: Container,
    gpu_encoders: frozenset[str],
    available_encoders: frozenset[str] | None,
    warnings: list[str],
) -> VideoPlan | None:
    stream = media_info.video_stream
    if stream is None:
        return None
    codec = VIDEO_CODECS[settings.video_codec]
    if codec.is_copy:
        return _plan_video_copy(stream, codec, settings, container, warnings)

    if settings.use_gpu and gpu_encoders and not codec.gpu_encoder:
        warnings.append(f"{codec.label} has no NVIDIA encoder; encoding on the CPU.")
    usable_gpu_encoders = gpu_encoders if settings.use_gpu else frozenset()
    encoder = resolve_encoder(codec, usable_gpu_encoders, available_encoders)
    assert encoder is not None

    width, height, scale_filter = _scaled_dimensions(stream, settings.resolution)
    filters = [scale_filter] if scale_filter else []
    fps = stream.fps
    if (target_fps := _reduced_frame_rate(stream, settings.frame_rate)) is not None:
        fps = target_fps
        filters.append(f"fps={settings.frame_rate}")

    keeps_10bit = settings.preserve_10bit and stream.is_10bit and encoder.pix_fmt_10bit
    return VideoPlan(
        stream=stream,
        codec=codec,
        encoder=encoder,
        quality=encoder.quality_value(settings.compression),
        speed=encoder.speed_value(settings.speed),
        width=width,
        height=height,
        fps=fps,
        pix_fmt=encoder.pix_fmt_10bit if keeps_10bit else encoder.pix_fmt_8bit,
        filters=tuple(filters),
    )


def _choose_audio_codec(
    settings: EncodeSettings, container: Container, source: StreamInfo, warnings: list[str]
) -> AudioCodec | None:
    """Return the codec to encode ``source`` with, or None to copy it unchanged."""
    container_default = AUDIO_CODECS[container.default_audio]
    if settings.audio_codec == "copy":
        if container.accepts_audio(source.codec):
            return None
        warnings.append(
            f"{container.label} cannot hold {source.codec} audio; "
            f"re-encoding to {container_default.label}."
        )
        return container_default
    if settings.audio_codec == "auto":
        return container_default
    chosen_codec = AUDIO_CODECS[settings.audio_codec]
    if not container.accepts_audio(chosen_codec.family):
        warnings.append(
            f"{container.label} cannot hold {chosen_codec.label}; using {container_default.label}."
        )
        return container_default
    return chosen_codec


def _plan_audio(
    media_info: MediaInfo, settings: EncodeSettings, container: Container, warnings: list[str]
) -> list[AudioPlan]:
    streams = media_info.audio_streams
    if settings.audio_codec == "none" or not streams:
        return []
    if not settings.keep_all_audio:
        streams = [next((stream for stream in streams if stream.is_default), streams[0])]
    plans = []
    for stream in streams:
        codec = _choose_audio_codec(settings, container, stream, warnings)
        if codec is None:
            plans.append(AudioPlan(stream, None, stream.bit_rate))
        elif codec.uses_bitrate:
            bit_rate = codec.bitrate_for(settings.audio_bitrate_kbps, stream.channels)
            plans.append(AudioPlan(stream, codec, bit_rate))
        else:
            plans.append(AudioPlan(stream, codec, None))
    return plans


def _left_out_subtitles_warning(
    left_out: list[StreamInfo], container: Container, ocr_languages: frozenset[str] | None
) -> str:
    warning = (
        f"{len(left_out)} image-based subtitle track(s) cannot be stored in "
        f"{container.label} and were left out."
    )
    if languages := missing_ocr_languages(left_out, ocr_languages):
        warning += f" Install Tesseract language data for {', '.join(languages)} to read them."
    elif ocr_languages is None and any(s.codec in OCR_SUBTITLE_CODECS for s in left_out):
        warning += " Install seconv and Tesseract to read them as text with OCR."
    return warning


def found_empty_by_ocr(stream: StreamInfo, ocr_files: dict[int, Path] | None) -> bool:
    """Whether OCR has run and found no subtitle pictures in ``stream`` to read."""
    return ocr_files is not None and stream.index not in ocr_files


def empty_subtitles_warning(streams: list[StreamInfo]) -> str:
    return (
        f"{len(streams)} image-based subtitle track(s) had no subtitles in them to read "
        "and were left out."
    )


def _plan_subtitles(
    media_info: MediaInfo,
    settings: EncodeSettings,
    container: Container,
    warnings: list[str],
    ocr_languages: frozenset[str] | None,
    ocr_files: dict[int, Path] | None,
) -> list[SubtitlePlan]:
    streams = media_info.subtitle_streams
    if not settings.keep_subtitles or not streams:
        return []
    target_codec = container.text_subtitle_codec
    if target_codec is None:
        warnings.append(f"{container.label} cannot hold subtitles; they were left out.")
        return []
    plans = []
    left_out = []
    empty = []
    for stream in streams:
        if container.keeps_image_subtitles:
            plans.append(SubtitlePlan(stream, "srt" if stream.codec == "mov_text" else "copy"))
        elif stream.codec in TEXT_SUBTITLE_CODECS:
            plans.append(
                SubtitlePlan(stream, "copy" if stream.codec == target_codec else target_codec)
            )
        elif can_read_with_ocr(stream, ocr_languages):
            if found_empty_by_ocr(stream, ocr_files):
                empty.append(stream)
            else:
                text_file = (ocr_files or {}).get(stream.index)
                plans.append(SubtitlePlan(stream, target_codec, text_file))
        else:
            left_out.append(stream)
    if left_out:
        warnings.append(_left_out_subtitles_warning(left_out, container, ocr_languages))
    if empty:
        warnings.append(empty_subtitles_warning(empty))
    return plans


def plan_conversion(
    media_info: MediaInfo,
    settings: EncodeSettings,
    gpu_encoders: frozenset[str] = frozenset(),
    available_encoders: frozenset[str] | None = None,
    ocr_languages: frozenset[str] | None = None,
    ocr_files: dict[int, Path] | None = None,
) -> ConversionPlan:
    """Work out streams, encoders and filters; ``available_encoders`` limits CPU encoders.

    Image subtitles that a container can't hold become text when ``ocr_languages``, Tesseract's,
    include theirs. ``ocr_files`` holds the WebVTT files OCR read them into, by stream index;
    a track OCR found empty has none and is left out. Without it they are planned without files.
    """
    container = CONTAINERS[settings.container]
    warnings: list[str] = []
    video = _plan_video(media_info, settings, container, gpu_encoders, available_encoders, warnings)
    audio = _plan_audio(media_info, settings, container, warnings)
    subtitles = _plan_subtitles(media_info, settings, container, warnings, ocr_languages, ocr_files)
    if video is None and not audio:
        raise PlanError("Nothing to convert: the file has no usable video or audio streams")
    return ConversionPlan(container, video, audio, subtitles, warnings)
