"""The Bflix preset: deciding, per file, how to export it for streaming in a browser.

A file becomes a plain MP4 when it has at most one audio track and no subtitles,
and a DASH export otherwise. Video that browsers play (8-bit 4:2:0 H.264, or
8 or 10-bit 4:2:0 AV1) is copied unless encoding it to AV1 saves enough space,
which a size check on short samples decides. Other video is always encoded to
AV1. AAC audio is copied and other audio is encoded to AAC. Image subtitles
are read as text with OCR when seconv and Tesseract with the track's language
are installed. Subtitles that can't become WebVTT are left out, and a file with
only those is skipped.
"""

import dataclasses
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from kiln.conversion.codecs import AUDIO_CODECS, TEXT_SUBTITLE_CODECS, AudioCodec
from kiln.conversion.plan import (
    AudioPlan,
    ConversionPlan,
    SubtitlePlan,
    changes_size_or_frame_rate,
    plan_conversion,
)
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.ocr.tools import OCR_SUBTITLE_CODECS, tesseract_language
from kiln.settings import EncodeSettings

PLAIN_MP4 = "mp4"
DASH_EXPORT = "dash"
SAMPLE_SECONDS = 20.0
WHOLE_VIDEO_CHECK_LIMIT_SECONDS = 180.0
ONLY_UNEXPORTABLE_SUBTITLES = "Skipped: only image subtitles"
ALREADY_FINE = "Already fine"

_SAMPLE_POSITIONS = (0.2, 0.5, 0.8)
_PLAYABLE_PIXEL_FORMATS = {
    "h264": frozenset({"yuv420p", "yuvj420p"}),
    "av1": frozenset({"yuv420p", "yuvj420p", "yuv420p10le"}),
}
_CODEC_NAMES = {"h264": "H.264", "hevc": "HEVC", "av1": "AV1", "mpeg4": "MPEG-4"}
_AV1_CODEC_KEY = "svt-av1"
_AAC = AUDIO_CODECS["aac"]
_AAC_DOWNMIXED_TO_7_1 = dataclasses.replace(_AAC, channel_layouts="7.1")
_MAX_AAC_CHANNELS = 8


class VideoAction(Enum):
    NO_VIDEO = "no video"
    CHECK_SIZE = "copy unless AV1 saves enough"
    ENCODE = "encode to AV1"


@dataclass(frozen=True)
class BflixDecision:
    """What the preset does with one file before the size check has run."""

    form: str
    video: VideoAction
    encode_reason: str = ""
    left_out: tuple[StreamInfo, ...] = ()
    skip_reason: str | None = None
    ocr_subtitles: tuple[StreamInfo, ...] = ()
    missing_ocr_languages: tuple[str, ...] = ()

    @property
    def left_out_warning(self) -> str | None:
        if not self.left_out:
            return None
        tracks = ", ".join(_describe_track(stream) for stream in self.left_out)
        warning = f"Left out {len(self.left_out)} track(s) that Bflix can't play: {tracks}"
        if self.missing_ocr_languages:
            languages = ", ".join(self.missing_ocr_languages)
            warning += f". Install Tesseract language data for {languages} to read them with OCR"
        return warning


@dataclass(frozen=True)
class SampleWindow:
    start: float
    seconds: float


@dataclass(frozen=True)
class SizeCheck:
    """Video bytes of the AV1 samples and of the same time ranges in the source."""

    sample_bytes: int
    source_bytes: int

    @property
    def saving_percent(self) -> int:
        if not self.source_bytes:
            return 0
        return round(100 * (1 - self.sample_bytes / self.source_bytes))

    def is_worth_encoding(self, min_saving_percent: int) -> bool:
        if not self.source_bytes:
            return False
        return self.sample_bytes * 100 <= self.source_bytes * (100 - min_saving_percent)

    def outcome(self, encodes: bool) -> str:
        saving = self.saving_percent
        if encodes:
            return f"Encoded video to AV1: saves about {saving}%"
        if saving < 0:
            return f"Copied video: AV1 would be {-saving}% larger"
        return f"Copied video: AV1 would save only {saving}%"


def _describe_track(stream: StreamInfo) -> str:
    language = f" {stream.language}" if stream.language else ""
    return f"#{stream.index}{language} ({stream.codec})"


def _codec_name(codec: str) -> str:
    return _CODEC_NAMES.get(codec, codec)


def is_playable_video(stream: StreamInfo) -> bool:
    return stream.pix_fmt in _PLAYABLE_PIXEL_FORMATS.get(stream.codec, frozenset())


def _video_decision(media_info: MediaInfo, settings: EncodeSettings) -> tuple[VideoAction, str]:
    stream = media_info.video_stream
    if stream is None:
        return VideoAction.NO_VIDEO, ""
    if not is_playable_video(stream):
        pixel_format = f" {stream.pix_fmt}" if stream.pix_fmt else ""
        return VideoAction.ENCODE, f"{_codec_name(stream.codec)}{pixel_format} can't play in Bflix"
    if changes_size_or_frame_rate(stream, settings):
        return VideoAction.ENCODE, "resolution or frame rate changed"
    return VideoAction.CHECK_SIZE, ""


def _extra_video_streams(media_info: MediaInfo) -> list[StreamInfo]:
    main_video = media_info.video_stream
    return [
        stream
        for stream in media_info.streams
        if stream.kind == "video" and not stream.is_attached_pic and stream is not main_video
    ]


def text_subtitles(media_info: MediaInfo) -> list[StreamInfo]:
    return [
        stream for stream in media_info.subtitle_streams if stream.codec in TEXT_SUBTITLE_CODECS
    ]


def _can_read_with_ocr(stream: StreamInfo, ocr_languages: frozenset[str] | None) -> bool:
    return (
        ocr_languages is not None
        and stream.codec in OCR_SUBTITLE_CODECS
        and tesseract_language(stream.language) in ocr_languages
    )


def decide(
    media_info: MediaInfo,
    settings: EncodeSettings,
    ocr_languages: frozenset[str] | None = None,
) -> BflixDecision:
    """Decide for one file. ``ocr_languages`` are Tesseract's, or None when OCR isn't set up."""
    texts = text_subtitles(media_info)
    image_subtitles = [
        stream for stream in media_info.subtitle_streams if stream.codec not in TEXT_SUBTITLE_CODECS
    ]
    ocr_subtitles = [s for s in image_subtitles if _can_read_with_ocr(s, ocr_languages)]
    unexportable_subtitles = [s for s in image_subtitles if s not in ocr_subtitles]
    missing_ocr_languages = []
    if ocr_languages is not None:
        missing_ocr_languages = sorted(
            {
                tesseract_language(stream.language)
                for stream in unexportable_subtitles
                if stream.codec in OCR_SUBTITLE_CODECS
            }
        )
    video, encode_reason = _video_decision(media_info, settings)
    has_subtitles = bool(texts or ocr_subtitles)
    form = DASH_EXPORT if len(media_info.audio_streams) > 1 or has_subtitles else PLAIN_MP4
    left_out = (*_extra_video_streams(media_info), *unexportable_subtitles)
    skip_reason = (
        ONLY_UNEXPORTABLE_SUBTITLES if unexportable_subtitles and not has_subtitles else None
    )
    return BflixDecision(
        form,
        video,
        encode_reason,
        left_out,
        skip_reason,
        tuple(ocr_subtitles),
        tuple(missing_ocr_languages),
    )


def sample_windows(duration: float) -> list[SampleWindow]:
    """Three 20-second samples around 20%, 50% and 80%, or the whole video when it is short."""
    if duration < WHOLE_VIDEO_CHECK_LIMIT_SECONDS:
        return [SampleWindow(0.0, duration)]
    return [
        SampleWindow(duration * position - SAMPLE_SECONDS / 2, SAMPLE_SECONDS)
        for position in _SAMPLE_POSITIONS
    ]


def _audio_plan(stream: StreamInfo, settings: EncodeSettings) -> AudioPlan:
    if stream.codec == "aac":
        return AudioPlan(stream, None, stream.bit_rate)
    codec: AudioCodec = _AAC_DOWNMIXED_TO_7_1 if stream.channels > _MAX_AAC_CHANNELS else _AAC
    return AudioPlan(stream, codec, codec.bitrate_for(settings.audio_bitrate_kbps, stream.channels))


def plan_bflix_conversion(
    media_info: MediaInfo,
    settings: EncodeSettings,
    decision: BflixDecision,
    encodes_video: bool,
    gpu_encoders: frozenset[str] = frozenset(),
    available_encoders: frozenset[str] | None = None,
    ocr_files: dict[int, Path] | None = None,
) -> ConversionPlan:
    """The conversion that the decision and the size check's verdict add up to.

    ``ocr_files`` holds the WebVTT files read from image subtitles, by stream index. Without
    it, the image subtitles that OCR will read are planned without a file yet.
    """
    video_settings = dataclasses.replace(
        settings,
        container=decision.form,
        video_codec=_AV1_CODEC_KEY if encodes_video else "copy",
        audio_codec="aac",
        keep_all_audio=True,
        keep_subtitles=False,
        resolution=settings.resolution if encodes_video else "source",
        frame_rate=settings.frame_rate if encodes_video else "source",
    )
    plan = plan_conversion(media_info, video_settings, gpu_encoders, available_encoders)
    audio = [_audio_plan(stream, settings) for stream in media_info.audio_streams]
    subtitles = [SubtitlePlan(stream, "webvtt") for stream in text_subtitles(media_info)]
    for stream in decision.ocr_subtitles:
        text_file = (ocr_files or {}).get(stream.index)
        subtitles.append(SubtitlePlan(stream, "webvtt", text_file))
    subtitles.sort(key=lambda subtitle: subtitle.stream.index)
    warnings = list(plan.warnings)
    if decision.left_out_warning:
        warnings.append(decision.left_out_warning)
    return dataclasses.replace(plan, audio=audio, subtitles=subtitles, warnings=warnings)


def is_already_fine(
    media_info: MediaInfo, decision: BflixDecision, index_comes_first: bool
) -> bool:
    """Whether the source is already a plain MP4 that Bflix plays, so no output is needed."""
    return (
        media_info.path.suffix.lower() == ".mp4"
        and media_info.format_name.startswith("mov,mp4")
        and decision.form == PLAIN_MP4
        and decision.video is VideoAction.CHECK_SIZE
        and not decision.left_out
        and all(stream.codec == "aac" for stream in media_info.audio_streams)
        and index_comes_first
    )


def larger_output_warning(source: StreamInfo, source_bytes: int, output_bytes: int) -> str | None:
    """A warning when encoding unplayable video to AV1 made it bigger than the source's."""
    if not source_bytes or output_bytes <= source_bytes:
        return None
    growth = round(100 * (output_bytes / source_bytes - 1))
    return (
        f"The AV1 video is about {growth}% larger than the source's "
        f"{_codec_name(source.codec)} video"
    )
