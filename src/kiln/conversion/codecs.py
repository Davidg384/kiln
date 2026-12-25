"""Static catalogue of encoders, user-facing codecs and output containers.

Codec "families" use FFprobe's ``codec_name`` values so a probed stream can be
matched directly against what a container accepts.
"""

from dataclasses import dataclass

SPEED_LABELS = ("Fastest", "Fast", "Balanced", "Slow", "Slowest")


@dataclass(frozen=True)
class EncoderProfile:
    """How to drive one FFmpeg encoder from the compression and speed sliders."""

    name: str
    quality_flag: str
    best_quality: int
    worst_quality: int
    speed_flag: str | None = None
    speed_values: tuple[str, ...] = ()
    extra_args: tuple[str, ...] = ()
    pix_fmt_8bit: str = "yuv420p"
    pix_fmt_10bit: str | None = None
    is_gpu: bool = False

    def quality_value(self, compression: int) -> int:
        compression = max(0, min(100, compression))
        quality_span = self.worst_quality - self.best_quality
        return round(self.best_quality + quality_span * compression / 100)

    def speed_value(self, speed_index: int) -> str | None:
        if not self.speed_values:
            return None
        clamped_index = max(0, min(len(self.speed_values) - 1, speed_index))
        return self.speed_values[clamped_index]


_X26X_PRESETS = ("veryfast", "faster", "medium", "slow", "veryslow")
_NVENC_PRESETS = ("p1", "p3", "p5", "p6", "p7")
_NVENC_RATE_CONTROL_ARGS = ("-rc", "vbr", "-b:v", "0", "-tune", "hq")

ENCODERS: dict[str, EncoderProfile] = {
    profile.name: profile
    for profile in (
        EncoderProfile(
            name="libx264",
            quality_flag="-crf",
            best_quality=16,
            worst_quality=34,
            speed_flag="-preset",
            speed_values=_X26X_PRESETS,
        ),
        EncoderProfile(
            name="libx265",
            quality_flag="-crf",
            best_quality=18,
            worst_quality=36,
            speed_flag="-preset",
            speed_values=_X26X_PRESETS,
            extra_args=("-x265-params", "log-level=error"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            name="libsvtav1",
            quality_flag="-crf",
            best_quality=20,
            worst_quality=52,
            speed_flag="-preset",
            speed_values=("12", "10", "8", "6", "4"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            name="libaom-av1",
            quality_flag="-crf",
            best_quality=20,
            worst_quality=52,
            speed_flag="-cpu-used",
            speed_values=("8", "6", "4", "3", "2"),
            extra_args=("-b:v", "0", "-row-mt", "1"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            name="libvpx-vp9",
            quality_flag="-crf",
            best_quality=20,
            worst_quality=52,
            speed_flag="-cpu-used",
            speed_values=("5", "4", "2", "1", "0"),
            extra_args=("-b:v", "0", "-row-mt", "1", "-deadline", "good"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            name="prores_ks",
            quality_flag="-profile:v",
            best_quality=3,
            worst_quality=0,
            extra_args=("-vendor", "apl0"),
            pix_fmt_8bit="yuv422p10le",
            pix_fmt_10bit="yuv422p10le",
        ),
        EncoderProfile(name="mpeg4", quality_flag="-q:v", best_quality=2, worst_quality=16),
        EncoderProfile(
            name="h264_nvenc",
            quality_flag="-cq",
            best_quality=18,
            worst_quality=36,
            speed_flag="-preset",
            speed_values=_NVENC_PRESETS,
            extra_args=_NVENC_RATE_CONTROL_ARGS,
            is_gpu=True,
        ),
        EncoderProfile(
            name="hevc_nvenc",
            quality_flag="-cq",
            best_quality=20,
            worst_quality=38,
            speed_flag="-preset",
            speed_values=_NVENC_PRESETS,
            extra_args=_NVENC_RATE_CONTROL_ARGS,
            pix_fmt_10bit="p010le",
            is_gpu=True,
        ),
        EncoderProfile(
            name="av1_nvenc",
            quality_flag="-cq",
            best_quality=22,
            worst_quality=50,
            speed_flag="-preset",
            speed_values=_NVENC_PRESETS,
            extra_args=_NVENC_RATE_CONTROL_ARGS,
            pix_fmt_10bit="p010le",
            is_gpu=True,
        ),
    )
}

NVENC_ENCODERS = tuple(name for name, profile in ENCODERS.items() if profile.is_gpu)


@dataclass(frozen=True)
class VideoCodec:
    key: str
    label: str
    family: str | None
    cpu_encoder: str | None
    gpu_encoder: str | None
    efficiency: float
    description: str

    @property
    def is_copy(self) -> bool:
        return self.cpu_encoder is None and self.gpu_encoder is None


VIDEO_CODECS: dict[str, VideoCodec] = {
    codec.key: codec
    for codec in (
        VideoCodec(
            key="svt-av1",
            label="AV1 · SVT-AV1",
            family="av1",
            cpu_encoder="libsvtav1",
            gpu_encoder="av1_nvenc",
            efficiency=0.50,
            description="Excellent compression with fast multi-threaded encoding.",
        ),
        VideoCodec(
            key="av1",
            label="AV1 · libaom",
            family="av1",
            cpu_encoder="libaom-av1",
            gpu_encoder="av1_nvenc",
            efficiency=0.48,
            description=(
                "Reference AV1 encoder. Slightly smaller files but much slower than SVT-AV1."
            ),
        ),
        VideoCodec(
            key="vp9",
            label="VP9",
            family="vp9",
            cpu_encoder="libvpx-vp9",
            gpu_encoder=None,
            efficiency=0.62,
            description=(
                "Open web codec with good compression. CPU only (NVENC has no VP9 encoder)."
            ),
        ),
        VideoCodec(
            key="hevc",
            label="H.265 / HEVC",
            family="hevc",
            cpu_encoder="libx265",
            gpu_encoder="hevc_nvenc",
            efficiency=0.62,
            description=(
                "Roughly half the size of H.264 at similar quality. Widely supported by devices."
            ),
        ),
        VideoCodec(
            key="h264",
            label="H.264 / AVC",
            family="h264",
            cpu_encoder="libx264",
            gpu_encoder="h264_nvenc",
            efficiency=1.00,
            description="Plays everywhere. Larger files than the newer codecs.",
        ),
        VideoCodec(
            key="prores",
            label="Apple ProRes",
            family="prores",
            cpu_encoder="prores_ks",
            gpu_encoder=None,
            efficiency=0.0,
            description=(
                "Editing intermediate with very large files. Compression picks the profile."
            ),
        ),
        VideoCodec(
            key="mpeg4",
            label="MPEG-4 Part 2 (Xvid)",
            family="mpeg4",
            cpu_encoder="mpeg4",
            gpu_encoder=None,
            efficiency=1.50,
            description="Legacy codec for old players and AVI files.",
        ),
        VideoCodec(
            key="copy",
            label="Copy (no re-encode)",
            family=None,
            cpu_encoder=None,
            gpu_encoder=None,
            efficiency=0.0,
            description=(
                "Keeps the original video stream untouched. Only remuxes it into a new container."
            ),
        ),
    )
}

SOURCE_CODEC_EFFICIENCY = {
    "av1": 0.50,
    "vp9": 0.62,
    "hevc": 0.62,
    "h264": 1.00,
    "vp8": 1.10,
    "mpeg4": 1.50,
    "msmpeg4v3": 1.60,
    "wmv3": 1.40,
    "vc1": 1.20,
    "mpeg2video": 2.00,
    "mjpeg": 6.00,
    "prores": 8.00,
    "dnxhd": 8.00,
}


@dataclass(frozen=True)
class AudioCodec:
    key: str
    label: str
    encoder: str | None
    family: str | None
    lossless: bool = False
    channel_layouts: str | None = None
    max_channels: int = 8
    max_bitrate: int | None = None

    @property
    def uses_bitrate(self) -> bool:
        return self.encoder is not None and not self.lossless

    def bitrate_for(self, stereo_kbps: int, channels: int) -> int:
        """Scale a stereo bitrate up for surround streams, within the encoder's limit."""
        channels = min(max(channels, 1), self.max_channels)
        bitrate = int(stereo_kbps * 1000 * max(1.0, channels / 2))
        return min(bitrate, self.max_bitrate) if self.max_bitrate else bitrate


# Other layouts make FFmpeg describe the channels in a way browsers can't decode.
BROWSER_AAC_CHANNEL_LAYOUTS = "5.1|5.0|4.0|3.0|stereo|mono"

AUDIO_CODECS: dict[str, AudioCodec] = {
    codec.key: codec
    for codec in (
        AudioCodec(key="auto", label="Auto (best for container)", encoder=None, family=None),
        AudioCodec(key="copy", label="Copy (no re-encode)", encoder=None, family=None),
        AudioCodec(
            key="aac",
            label="AAC",
            encoder="aac",
            family="aac",
            channel_layouts=BROWSER_AAC_CHANNEL_LAYOUTS,
            max_channels=6,
        ),
        AudioCodec(
            key="opus",
            label="Opus",
            encoder="libopus",
            family="opus",
            channel_layouts="7.1|5.1|stereo|mono",
        ),
        AudioCodec(
            key="mp3",
            label="MP3",
            encoder="libmp3lame",
            family="mp3",
            channel_layouts="stereo|mono",
            max_channels=2,
            max_bitrate=320_000,
        ),
        AudioCodec(key="vorbis", label="Vorbis", encoder="libvorbis", family="vorbis"),
        AudioCodec(
            key="ac3",
            label="Dolby Digital (AC-3)",
            encoder="ac3",
            family="ac3",
            channel_layouts="5.1|stereo|mono",
            max_channels=6,
            max_bitrate=640_000,
        ),
        AudioCodec(
            key="flac", label="FLAC (lossless)", encoder="flac", family="flac", lossless=True
        ),
        AudioCodec(
            key="pcm",
            label="PCM 16-bit (uncompressed)",
            encoder="pcm_s16le",
            family="pcm_s16le",
            lossless=True,
        ),
        AudioCodec(key="none", label="No audio", encoder=None, family=None),
    )
}

TEXT_SUBTITLE_CODECS = frozenset({"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"})


@dataclass(frozen=True)
class Container:
    key: str
    label: str
    extension: str
    muxer: str | None
    video_families: frozenset[str] | None
    audio_families: frozenset[str] | None
    default_audio: str
    text_subtitle_codec: str | None
    keeps_image_subtitles: bool = False
    extra_args: tuple[str, ...] = ()
    is_dash: bool = False

    def accepts_video(self, family: str | None) -> bool:
        return self.video_families is None or family in self.video_families

    def accepts_audio(self, family: str | None) -> bool:
        if family is None:
            return False
        if self.audio_families is None:
            return True
        return family in self.audio_families or (
            family.startswith("pcm_") and "pcm_s16le" in self.audio_families
        )


_MP4_VIDEO_FAMILIES = frozenset({"h264", "hevc", "av1", "vp9", "mpeg4"})
_MP4_AUDIO_FAMILIES = frozenset({"aac", "mp3", "opus", "ac3", "eac3", "flac", "alac"})
_FASTSTART_ARGS = ("-movflags", "+faststart")

CONTAINERS: dict[str, Container] = {
    container.key: container
    for container in (
        Container(
            key="mp4",
            label="MP4",
            extension=".mp4",
            muxer=None,
            video_families=_MP4_VIDEO_FAMILIES,
            audio_families=_MP4_AUDIO_FAMILIES,
            default_audio="aac",
            text_subtitle_codec="mov_text",
            extra_args=_FASTSTART_ARGS,
        ),
        Container(
            key="mkv",
            label="MKV (Matroska)",
            extension=".mkv",
            muxer=None,
            video_families=None,
            audio_families=None,
            default_audio="opus",
            text_subtitle_codec="copy",
            keeps_image_subtitles=True,
        ),
        Container(
            key="webm",
            label="WebM",
            extension=".webm",
            muxer=None,
            video_families=frozenset({"av1", "vp9", "vp8"}),
            audio_families=frozenset({"opus", "vorbis"}),
            default_audio="opus",
            text_subtitle_codec="webvtt",
        ),
        Container(
            key="mov",
            label="MOV (QuickTime)",
            extension=".mov",
            muxer=None,
            video_families=frozenset({"h264", "hevc", "prores", "mpeg4"}),
            audio_families=frozenset({"aac", "alac", "mp3", "ac3", "pcm_s16le", "pcm_s24le"}),
            default_audio="aac",
            text_subtitle_codec="mov_text",
            extra_args=_FASTSTART_ARGS,
        ),
        Container(
            key="m4v",
            label="M4V",
            extension=".m4v",
            muxer="mp4",
            video_families=_MP4_VIDEO_FAMILIES,
            audio_families=_MP4_AUDIO_FAMILIES,
            default_audio="aac",
            text_subtitle_codec="mov_text",
            extra_args=_FASTSTART_ARGS,
        ),
        Container(
            key="avi",
            label="AVI",
            extension=".avi",
            muxer=None,
            video_families=frozenset({"h264", "mpeg4", "mjpeg"}),
            audio_families=frozenset({"mp3", "ac3", "pcm_s16le"}),
            default_audio="mp3",
            text_subtitle_codec=None,
        ),
        Container(
            key="dash",
            label="DASH export (MP4)",
            extension=".mpd",
            muxer="dash",
            video_families=frozenset({"av1", "h264"}),
            audio_families=frozenset({"aac"}),
            default_audio="aac",
            text_subtitle_codec="webvtt",
            is_dash=True,
        ),
    )
}

APPLE_CONTAINERS = frozenset({"mp4", "m4v", "mov"})


def compatible_video_codecs(container_key: str) -> list[VideoCodec]:
    container = CONTAINERS[container_key]
    return [
        codec
        for codec in VIDEO_CODECS.values()
        if codec.is_copy or container.accepts_video(codec.family)
    ]


def compatible_audio_codecs(container_key: str) -> list[AudioCodec]:
    container = CONTAINERS[container_key]
    return [
        codec
        for codec in AUDIO_CODECS.values()
        if codec.family is None or container.accepts_audio(codec.family)
    ]
