"""Rough processing-time estimates, which learn from the encodes that have run.

Encoding time is modelled as output pixels divided by the encoder's throughput
in pixels per second. Until an encoder and speed preset have been measured on
this computer, a typical desktop figure is used, scaled by the speed preset.
Copying streams is modelled as reading the source at disk speed.
"""

from dataclasses import dataclass, field

from kiln.conversion.plan import ConversionPlan, VideoPlan

COPY_BYTES_PER_SECOND = 200e6
AUDIO_ENCODE_SPEED = 300.0
_DEFAULT_FPS = 30.0
_FULL_HD_PIXELS = 1920 * 1080
_TYPICAL_FULL_HD_FPS_AT_MIDDLE_SPEED = {
    "libx264": 150,
    "libx265": 35,
    "libsvtav1": 60,
    "libaom-av1": 4,
    "libvpx-vp9": 12,
    "prores_ks": 80,
    "mpeg4": 300,
    "h264_nvenc": 400,
    "hevc_nvenc": 350,
    "av1_nvenc": 300,
}
_TYPICAL_FULL_HD_FPS = 60
_SPEED_STEP_FACTOR = 2.0
_MEASUREMENT_WEIGHT = 0.5
_MIN_MEASURED_SECONDS = 2.0


def _speed_key(video: VideoPlan) -> str:
    assert video.encoder is not None
    return f"{video.encoder.name}:{video.speed or ''}"


def output_pixels(video: VideoPlan, duration: float) -> float:
    return video.width * video.height * (video.fps or _DEFAULT_FPS) * duration


def _typical_pixel_rate(video: VideoPlan) -> float:
    encoder = video.encoder
    assert encoder is not None
    fps = _TYPICAL_FULL_HD_FPS_AT_MIDDLE_SPEED.get(encoder.name, _TYPICAL_FULL_HD_FPS)
    rate = fps * _FULL_HD_PIXELS
    if video.speed in encoder.speed_values:
        steps_faster = len(encoder.speed_values) // 2 - encoder.speed_values.index(video.speed)
        rate *= _SPEED_STEP_FACTOR**steps_faster
    return rate


@dataclass
class EncodeSpeeds:
    """Measured encoder throughput in pixels per second, by encoder and speed preset."""

    pixel_rates: dict[str, float] = field(default_factory=dict)

    def pixel_rate(self, video: VideoPlan) -> float:
        return self.pixel_rates.get(_speed_key(video)) or _typical_pixel_rate(video)

    def is_measured(self, video: VideoPlan) -> bool:
        return _speed_key(video) in self.pixel_rates

    def record(self, video: VideoPlan, pixels: float, seconds: float) -> None:
        """Blend in one measured encode; very short ones are too noisy to count."""
        if video.encoder is None or seconds < _MIN_MEASURED_SECONDS or pixels <= 0:
            return
        measured = pixels / seconds
        key = _speed_key(video)
        previous = self.pixel_rates.get(key)
        if previous:
            measured = previous + (measured - previous) * _MEASUREMENT_WEIGHT
        self.pixel_rates[key] = measured


def copy_seconds(size_bytes: int) -> float:
    return size_bytes / COPY_BYTES_PER_SECOND


def encode_seconds(video: VideoPlan, duration: float, speeds: EncodeSpeeds) -> float:
    return output_pixels(video, duration) / speeds.pixel_rate(video)


def estimate_conversion_seconds(
    plan: ConversionPlan, duration: float, source_size: int, speeds: EncodeSpeeds
) -> float:
    video = plan.video
    if video is not None and video.encoder is not None:
        return encode_seconds(video, duration, speeds)
    seconds = copy_seconds(source_size)
    if any(not audio.is_copy for audio in plan.audio):
        seconds = max(seconds, duration / AUDIO_ENCODE_SPEED)
    return seconds
