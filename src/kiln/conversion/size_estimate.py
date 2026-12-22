"""Rough output-size estimates.

Constant-quality encoders don't produce a predictable bitrate, so this models
bits per pixel for H.264, scales it by each codec's relative efficiency, and
caps it by what the source stream would need in the target codec.
"""

from kiln.conversion.codecs import SOURCE_CODEC_EFFICIENCY
from kiln.conversion.plan import AudioPlan, ConversionPlan, VideoPlan
from kiln.ffmpeg.probe import MediaInfo, StreamInfo

_H264_BITS_PER_PIXEL_AT_BEST_QUALITY = 0.20
_H264_BITS_PER_PIXEL_AT_WORST_QUALITY = 0.022
_RESOLUTION_SCALING_EXPONENT = 0.15
_REFERENCE_PIXEL_COUNT = 1920 * 1080
_REFERENCE_PRORES_FPS = 29.97
_DEFAULT_FPS = 30.0
_GPU_ENCODER_SIZE_PENALTY = 1.15
_SOURCE_CAP_MARGIN = 1.1
_CONTAINER_OVERHEAD = 1.015
_PRORES_1080P30_BIT_RATE_BY_PROFILE = {0: 45e6, 1: 102e6, 2: 147e6, 3: 220e6}
_DEFAULT_AUDIO_BIT_RATE = 192_000
_DEFAULT_SAMPLE_RATE = 48_000
_PCM_BITS_PER_SAMPLE = 16
_FLAC_COMPRESSION_RATIO = 0.6


def _compression_fraction(video: VideoPlan) -> float:
    encoder = video.encoder
    assert encoder is not None and video.quality is not None
    quality_span = encoder.worst_quality - encoder.best_quality
    return (video.quality - encoder.best_quality) / quality_span if quality_span else 0.0


def _source_bit_rate_cap(
    media_info: MediaInfo, video: VideoPlan, output_pixel_rate: float
) -> float | None:
    source_bit_rate = media_info.video_bit_rate()
    source = video.stream
    if not source_bit_rate or not source.width or not source.height:
        return None
    source_pixel_rate = source.width * source.height * (source.fps or _DEFAULT_FPS)
    source_efficiency = SOURCE_CODEC_EFFICIENCY.get(source.codec, 1.0)
    efficiency_ratio = video.codec.efficiency / source_efficiency
    pixel_rate_ratio = output_pixel_rate / source_pixel_rate
    return source_bit_rate * efficiency_ratio * pixel_rate_ratio * _SOURCE_CAP_MARGIN


def _prores_bit_rate(video: VideoPlan, output_pixel_rate: float) -> float:
    reference_pixel_rate = _REFERENCE_PIXEL_COUNT * _REFERENCE_PRORES_FPS
    profile_bit_rate = _PRORES_1080P30_BIT_RATE_BY_PROFILE[video.quality or 0]
    return profile_bit_rate * output_pixel_rate / reference_pixel_rate


def estimate_video_bit_rate(media_info: MediaInfo, video: VideoPlan) -> float:
    if video.encoder is None:
        return float(media_info.video_bit_rate() or 0)
    pixel_count = max(video.width * video.height, 1)
    output_pixel_rate = pixel_count * (video.fps or _DEFAULT_FPS)
    if video.codec.key == "prores":
        return _prores_bit_rate(video, output_pixel_rate)

    quality_ratio = _H264_BITS_PER_PIXEL_AT_WORST_QUALITY / _H264_BITS_PER_PIXEL_AT_BEST_QUALITY
    compression_fraction = _compression_fraction(video)
    bits_per_pixel = _H264_BITS_PER_PIXEL_AT_BEST_QUALITY * quality_ratio**compression_fraction
    bits_per_pixel *= (_REFERENCE_PIXEL_COUNT / pixel_count) ** _RESOLUTION_SCALING_EXPONENT
    bit_rate = bits_per_pixel * output_pixel_rate * video.codec.efficiency
    if video.encoder.is_gpu:
        bit_rate *= _GPU_ENCODER_SIZE_PENALTY
    cap = _source_bit_rate_cap(media_info, video, output_pixel_rate)
    return min(bit_rate, cap) if cap else bit_rate


def _uncompressed_audio_bit_rate(stream: StreamInfo, max_channels: int = 8) -> float:
    channels = min(stream.channels or 2, max_channels)
    return (stream.sample_rate or _DEFAULT_SAMPLE_RATE) * _PCM_BITS_PER_SAMPLE * channels


def estimate_audio_bit_rate(audio: AudioPlan) -> float:
    if audio.codec is None:
        return float(audio.stream.bit_rate or _DEFAULT_AUDIO_BIT_RATE)
    if audio.bit_rate:
        return float(audio.bit_rate)
    uncompressed_bit_rate = _uncompressed_audio_bit_rate(audio.stream, audio.codec.max_channels)
    if audio.codec.key == "flac":
        return uncompressed_bit_rate * _FLAC_COMPRESSION_RATIO
    return uncompressed_bit_rate


def estimate_conversion_size(media_info: MediaInfo, plan: ConversionPlan) -> int:
    bit_rate = estimate_video_bit_rate(media_info, plan.video) if plan.video else 0.0
    bit_rate += sum(estimate_audio_bit_rate(audio) for audio in plan.audio)
    return int(bit_rate * media_info.duration / 8 * _CONTAINER_OVERHEAD)


def _copied_stream_bit_rate(media_info: MediaInfo, stream: StreamInfo) -> float:
    if stream.kind == "video":
        main_video = media_info.video_stream
        if main_video is not None and main_video.index == stream.index:
            return float(media_info.video_bit_rate() or 0)
        return float(stream.bit_rate or 0)
    if stream.kind == "audio":
        return float(stream.bit_rate or _DEFAULT_AUDIO_BIT_RATE)
    return 0.0


def estimate_extraction_size(media_info: MediaInfo, streams: list[StreamInfo]) -> int:
    bit_rate = sum(_copied_stream_bit_rate(media_info, stream) for stream in streams)
    return int(bit_rate * media_info.duration / 8)
