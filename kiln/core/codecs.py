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
        span = self.worst_quality - self.best_quality
        return round(self.best_quality + span * compression / 100)

    def speed_value(self, speed_index: int) -> str | None:
        if not self.speed_values:
            return None
        return self.speed_values[max(0, min(len(self.speed_values) - 1, speed_index))]


_NVENC_SPEEDS = ("p1", "p3", "p5", "p6", "p7")
_NVENC_ARGS = ("-rc", "vbr", "-b:v", "0", "-tune", "hq")

ENCODERS: dict[str, EncoderProfile] = {
    profile.name: profile
    for profile in (
        EncoderProfile(
            "libx264",
            "-crf",
            16,
            34,
            "-preset",
            ("veryfast", "faster", "medium", "slow", "veryslow"),
        ),
        EncoderProfile(
            "libx265",
            "-crf",
            18,
            36,
            "-preset",
            ("veryfast", "faster", "medium", "slow", "veryslow"),
            ("-x265-params", "log-level=error"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            "libsvtav1",
            "-crf",
            20,
            52,
            "-preset",
            ("12", "10", "8", "6", "4"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            "libaom-av1",
            "-crf",
            20,
            52,
            "-cpu-used",
            ("8", "6", "4", "3", "2"),
            ("-b:v", "0", "-row-mt", "1"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            "libvpx-vp9",
            "-crf",
            20,
            52,
            "-cpu-used",
            ("5", "4", "2", "1", "0"),
            ("-b:v", "0", "-row-mt", "1", "-deadline", "good"),
            pix_fmt_10bit="yuv420p10le",
        ),
        EncoderProfile(
            "prores_ks",
            "-profile:v",
            3,
            0,
            extra_args=("-vendor", "apl0"),
            pix_fmt_8bit="yuv422p10le",
            pix_fmt_10bit="yuv422p10le",
        ),
        EncoderProfile("mpeg4", "-q:v", 2, 16),
        EncoderProfile(
            "h264_nvenc", "-cq", 18, 36, "-preset", _NVENC_SPEEDS, _NVENC_ARGS, is_gpu=True
        ),
        EncoderProfile(
            "hevc_nvenc",
            "-cq",
            20,
            38,
            "-preset",
            _NVENC_SPEEDS,
            _NVENC_ARGS,
            pix_fmt_10bit="p010le",
            is_gpu=True,
        ),
        EncoderProfile(
            "av1_nvenc",
            "-cq",
            22,
            50,
            "-preset",
            _NVENC_SPEEDS,
            _NVENC_ARGS,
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
            "svt-av1",
            "AV1 · SVT-AV1",
            "av1",
            "libsvtav1",
            "av1_nvenc",
            0.50,
            "Excellent compression with fast multi-threaded encoding.",
        ),
        VideoCodec(
            "av1",
            "AV1 · libaom",
            "av1",
            "libaom-av1",
            "av1_nvenc",
            0.48,
            "Reference AV1 encoder. Slightly smaller files but much slower than SVT-AV1.",
        ),
        VideoCodec(
            "vp9",
            "VP9",
            "vp9",
            "libvpx-vp9",
            None,
            0.62,
            "Open web codec with good compression. CPU only (NVENC has no VP9 encoder).",
        ),
        VideoCodec(
            "hevc",
            "H.265 / HEVC",
            "hevc",
            "libx265",
            "hevc_nvenc",
            0.62,
            "Roughly half the size of H.264 at similar quality. Widely supported by devices.",
        ),
        VideoCodec(
            "h264",
            "H.264 / AVC",
            "h264",
            "libx264",
            "h264_nvenc",
            1.00,
            "Plays everywhere. Larger files than the newer codecs.",
        ),
        VideoCodec(
            "prores",
            "Apple ProRes",
            "prores",
            "prores_ks",
            None,
            0.0,
            "Editing intermediate with very large files. Compression picks the profile.",
        ),
        VideoCodec(
            "mpeg4",
            "MPEG-4 Part 2 (Xvid)",
            "mpeg4",
            "mpeg4",
            None,
            1.50,
            "Legacy codec for old players and AVI files.",
        ),
        VideoCodec(
            "copy",
            "Copy (no re-encode)",
            None,
            None,
            None,
            0.0,
            "Keeps the original video stream untouched. Only remuxes it into a new container.",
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


AUDIO_CODECS: dict[str, AudioCodec] = {
    codec.key: codec
    for codec in (
        AudioCodec("auto", "Auto (best for container)", None, None),
        AudioCodec("copy", "Copy (no re-encode)", None, None),
        AudioCodec("aac", "AAC", "aac", "aac"),
        AudioCodec("opus", "Opus", "libopus", "opus", channel_layouts="7.1|5.1|stereo|mono"),
        AudioCodec(
            "mp3",
            "MP3",
            "libmp3lame",
            "mp3",
            channel_layouts="stereo|mono",
            max_channels=2,
            max_bitrate=320_000,
        ),
        AudioCodec("vorbis", "Vorbis", "libvorbis", "vorbis"),
        AudioCodec(
            "ac3",
            "Dolby Digital (AC-3)",
            "ac3",
            "ac3",
            channel_layouts="5.1|stereo|mono",
            max_channels=6,
            max_bitrate=640_000,
        ),
        AudioCodec("flac", "FLAC (lossless)", "flac", "flac", lossless=True),
        AudioCodec("pcm", "PCM 16-bit (uncompressed)", "pcm_s16le", "pcm_s16le", lossless=True),
        AudioCodec("none", "No audio", None, None),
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


_MP4_VIDEO = frozenset({"h264", "hevc", "av1", "vp9", "mpeg4"})
_MP4_AUDIO = frozenset({"aac", "mp3", "opus", "ac3", "eac3", "flac", "alac"})
_FASTSTART = ("-movflags", "+faststart")

CONTAINERS: dict[str, Container] = {
    container.key: container
    for container in (
        Container(
            "mp4", "MP4", ".mp4", None, _MP4_VIDEO, _MP4_AUDIO, "aac", "mov_text", False, _FASTSTART
        ),
        Container(
            "mkv",
            "MKV (Matroska)",
            ".mkv",
            None,
            None,
            None,
            "opus",
            "copy",
            keeps_image_subtitles=True,
        ),
        Container(
            "webm",
            "WebM",
            ".webm",
            None,
            frozenset({"av1", "vp9", "vp8"}),
            frozenset({"opus", "vorbis"}),
            "opus",
            "webvtt",
        ),
        Container(
            "mov",
            "MOV (QuickTime)",
            ".mov",
            None,
            frozenset({"h264", "hevc", "prores", "mpeg4"}),
            frozenset({"aac", "alac", "mp3", "ac3", "pcm_s16le", "pcm_s24le"}),
            "aac",
            "mov_text",
            False,
            _FASTSTART,
        ),
        Container(
            "m4v",
            "M4V",
            ".m4v",
            "mp4",
            _MP4_VIDEO,
            _MP4_AUDIO,
            "aac",
            "mov_text",
            False,
            _FASTSTART,
        ),
        Container(
            "avi",
            "AVI",
            ".avi",
            None,
            frozenset({"h264", "mpeg4", "mjpeg"}),
            frozenset({"mp3", "ac3", "pcm_s16le"}),
            "mp3",
            None,
        ),
    )
}

APPLE_CONTAINERS = frozenset({"mp4", "m4v", "mov"})


def compatible_video_codecs(container_key: str) -> list[VideoCodec]:
    container = CONTAINERS[container_key]
    return [c for c in VIDEO_CODECS.values() if c.is_copy or container.accepts_video(c.family)]


def compatible_audio_codecs(container_key: str) -> list[AudioCodec]:
    container = CONTAINERS[container_key]
    return [
        c for c in AUDIO_CODECS.values() if c.family is None or container.accepts_audio(c.family)
    ]
