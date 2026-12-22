"""Rough output-size estimates.

Constant-quality encoders don't produce a predictable bitrate, so this models
bits per pixel for H.264, scales it by each codec's relative efficiency, and
caps it by what the source stream would need in the target codec.
"""

from kiln.core.codecs import SOURCE_CODEC_EFFICIENCY
from kiln.core.media_info import MediaInfo, StreamInfo
from kiln.core.plan import AudioPlan, ConversionPlan, VideoPlan

_H264_BPP_BEST = 0.20
_H264_BPP_WORST = 0.022
_REFERENCE_PIXELS = 1920 * 1080
_DEFAULT_FPS = 30.0
_GPU_PENALTY = 1.15
_SOURCE_CAP_MARGIN = 1.1
_CONTAINER_OVERHEAD = 1.015
_PRORES_1080P30_BPS = {0: 45e6, 1: 102e6, 2: 147e6, 3: 220e6}
_DEFAULT_AUDIO_BPS = 192_000
_FLAC_RATIO = 0.6


def _compression_fraction(video: VideoPlan) -> float:
    encoder = video.encoder
    assert encoder is not None and video.quality is not None
    span = encoder.worst_quality - encoder.best_quality
    return (video.quality - encoder.best_quality) / span if span else 0.0


def _source_cap(info: MediaInfo, video: VideoPlan, pixel_rate: float) -> float | None:
    source_rate = info.video_bit_rate()
    source = video.stream
    if not source_rate or not source.width or not source.height:
        return None
    source_pixel_rate = source.width * source.height * (source.fps or _DEFAULT_FPS)
    efficiency_ratio = video.codec.efficiency / SOURCE_CODEC_EFFICIENCY.get(source.codec, 1.0)
    return source_rate * efficiency_ratio * (pixel_rate / source_pixel_rate) * _SOURCE_CAP_MARGIN


def estimate_video_bit_rate(info: MediaInfo, video: VideoPlan) -> float:
    if video.encoder is None:
        return float(info.video_bit_rate() or 0)
    pixels = max(video.width * video.height, 1)
    pixel_rate = pixels * (video.fps or _DEFAULT_FPS)
    if video.codec.key == "prores":
        reference_rate = _REFERENCE_PIXELS * 29.97
        return _PRORES_1080P30_BPS[video.quality or 0] * pixel_rate / reference_rate

    fraction = _compression_fraction(video)
    bpp = _H264_BPP_BEST * (_H264_BPP_WORST / _H264_BPP_BEST) ** fraction
    bpp *= (_REFERENCE_PIXELS / pixels) ** 0.15
    bit_rate = bpp * pixel_rate * video.codec.efficiency
    if video.encoder.is_gpu:
        bit_rate *= _GPU_PENALTY
    cap = _source_cap(info, video, pixel_rate)
    return min(bit_rate, cap) if cap else bit_rate


def _uncompressed_audio_rate(stream: StreamInfo, max_channels: int = 8) -> float:
    channels = min(stream.channels or 2, max_channels)
    return (stream.sample_rate or 48_000) * 16 * channels


def estimate_audio_bit_rate(audio: AudioPlan) -> float:
    if audio.codec is None:
        return float(audio.stream.bit_rate or _DEFAULT_AUDIO_BPS)
    if audio.bit_rate:
        return float(audio.bit_rate)
    raw = _uncompressed_audio_rate(audio.stream, audio.codec.max_channels)
    return raw * _FLAC_RATIO if audio.codec.key == "flac" else raw


def estimate_conversion_size(info: MediaInfo, plan: ConversionPlan) -> int:
    bit_rate = estimate_video_bit_rate(info, plan.video) if plan.video else 0.0
    bit_rate += sum(estimate_audio_bit_rate(a) for a in plan.audio)
    return int(bit_rate * info.duration / 8 * _CONTAINER_OVERHEAD)


def _stream_bit_rate(info: MediaInfo, stream: StreamInfo) -> float:
    if stream.kind == "video":
        main = info.video
        if main is not None and main.index == stream.index:
            return float(info.video_bit_rate() or 0)
        return float(stream.bit_rate or 0)
    if stream.kind == "audio":
        return float(stream.bit_rate or _DEFAULT_AUDIO_BPS)
    return 0.0


def estimate_extraction_size(info: MediaInfo, streams: list[StreamInfo]) -> int:
    bit_rate = sum(_stream_bit_rate(info, s) for s in streams)
    return int(bit_rate * info.duration / 8)
