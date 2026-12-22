from kiln.conversion.plan import plan_conversion
from kiln.conversion.size_estimate import estimate_conversion_size, estimate_extraction_size
from kiln.ffmpeg.probe import MediaInfo
from kiln.settings import EncodeSettings


def _estimated_size(media_info: MediaInfo, **settings: object) -> int:
    encode_settings = EncodeSettings(**settings)  # type: ignore[arg-type]
    return estimate_conversion_size(media_info, plan_conversion(media_info, encode_settings))


def test_more_compression_means_smaller_estimate(movie: MediaInfo) -> None:
    sizes = [
        _estimated_size(movie, video_codec="hevc", compression=compression)
        for compression in (0, 30, 60, 100)
    ]
    assert sizes == sorted(sizes, reverse=True)
    assert sizes[0] > sizes[-1] * 3


def test_newer_codecs_estimate_smaller(movie: MediaInfo) -> None:
    h264 = _estimated_size(movie, video_codec="h264", compression=50)
    hevc = _estimated_size(movie, video_codec="hevc", compression=50)
    av1 = _estimated_size(movie, video_codec="svt-av1", compression=50)
    assert h264 > hevc > av1


def test_lower_resolution_estimates_smaller(movie: MediaInfo) -> None:
    full = _estimated_size(movie, video_codec="h264", audio_codec="none")
    small = _estimated_size(movie, video_codec="h264", audio_codec="none", resolution="480")
    assert small < full / 3


def test_reencode_capped_by_source_bitrate(movie: MediaInfo) -> None:
    near_lossless = _estimated_size(movie, video_codec="h264", compression=0, audio_codec="copy")
    assert near_lossless <= movie.file_size * 1.2


def test_copy_matches_source_stream_sizes(movie: MediaInfo) -> None:
    copied = _estimated_size(movie, video_codec="copy", audio_codec="copy", keep_subtitles=False)
    source_streams = sum(stream.bit_rate or 0 for stream in movie.streams) * movie.duration / 8
    assert abs(copied - source_streams) / source_streams < 0.05


def test_prores_is_much_larger_than_h264(movie: MediaInfo) -> None:
    prores = _estimated_size(movie, container="mov", video_codec="prores")
    h264 = _estimated_size(movie, container="mov", video_codec="h264")
    assert prores > h264 * 5


def test_extraction_size_sums_stream_bitrates(movie: MediaInfo) -> None:
    video, ac3_audio = movie.streams[0], movie.streams[1]
    expected = (8_000_000 + 640_000) * movie.duration / 8
    assert estimate_extraction_size(movie, [video, ac3_audio]) == int(expected)
