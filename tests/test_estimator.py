from kiln.core.estimator import estimate_conversion_size, estimate_extraction_size
from kiln.core.media_info import MediaInfo
from kiln.core.plan import plan_conversion
from kiln.core.settings import EncodeSettings


def _estimate(info: MediaInfo, **settings: object) -> int:
    encode = EncodeSettings(**settings)  # type: ignore[arg-type]
    return estimate_conversion_size(info, plan_conversion(info, encode))


def test_more_compression_means_smaller_estimate(movie: MediaInfo) -> None:
    sizes = [_estimate(movie, video_codec="hevc", compression=c) for c in (0, 30, 60, 100)]
    assert sizes == sorted(sizes, reverse=True)
    assert sizes[0] > sizes[-1] * 3


def test_newer_codecs_estimate_smaller(movie: MediaInfo) -> None:
    h264 = _estimate(movie, video_codec="h264", compression=50)
    hevc = _estimate(movie, video_codec="hevc", compression=50)
    av1 = _estimate(movie, video_codec="svt-av1", compression=50)
    assert h264 > hevc > av1


def test_lower_resolution_estimates_smaller(movie: MediaInfo) -> None:
    full = _estimate(movie, video_codec="h264", audio_codec="none")
    small = _estimate(movie, video_codec="h264", audio_codec="none", resolution="480")
    assert small < full / 3


def test_reencode_capped_by_source_bitrate(movie: MediaInfo) -> None:
    near_lossless = _estimate(movie, video_codec="h264", compression=0, audio_codec="copy")
    assert near_lossless <= movie.size * 1.2


def test_copy_matches_source_stream_sizes(movie: MediaInfo) -> None:
    copied = _estimate(movie, video_codec="copy", audio_codec="copy", keep_subtitles=False)
    streams = sum(s.bit_rate or 0 for s in movie.streams) * movie.duration / 8
    assert abs(copied - streams) / streams < 0.05


def test_prores_is_much_larger_than_h264(movie: MediaInfo) -> None:
    prores = _estimate(movie, container="mov", video_codec="prores")
    h264 = _estimate(movie, container="mov", video_codec="h264")
    assert prores > h264 * 5


def test_extraction_size_sums_stream_bitrates(movie: MediaInfo) -> None:
    video, ac3 = movie.streams[0], movie.streams[1]
    expected = (8_000_000 + 640_000) * movie.duration / 8
    assert estimate_extraction_size(movie, [video, ac3]) == int(expected)
