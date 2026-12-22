import pytest

from kiln.core.codecs import CONTAINERS, VIDEO_CODECS, compatible_video_codecs
from kiln.core.media_info import MediaInfo
from kiln.core.plan import PlanError, plan_conversion
from kiln.core.settings import EncodeSettings
from tests.conftest import audio_stream, make_info, video_stream

ALL_NVENC = frozenset({"h264_nvenc", "hevc_nvenc", "av1_nvenc"})


def test_gpu_encoder_chosen_when_enabled_and_available(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="hevc", use_gpu=True), ALL_NVENC)
    assert plan.video is not None and plan.video.encoder is not None
    assert plan.video.encoder.name == "hevc_nvenc"
    assert plan.uses_gpu


def test_cpu_encoder_used_when_gpu_toggled_off(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="hevc", use_gpu=False), ALL_NVENC)
    assert plan.video is not None and plan.video.encoder is not None
    assert plan.video.encoder.name == "libx265"
    assert not plan.uses_gpu


def test_codec_without_nvenc_falls_back_to_cpu_with_warning(movie: MediaInfo) -> None:
    settings = EncodeSettings(container="webm", video_codec="vp9", use_gpu=True)
    plan = plan_conversion(movie, settings, ALL_NVENC)
    assert plan.video is not None and plan.video.encoder is not None
    assert plan.video.encoder.name == "libvpx-vp9"
    assert any("no NVIDIA encoder" in w for w in plan.warnings)


def test_missing_cpu_encoder_is_reported(movie: MediaInfo) -> None:
    with pytest.raises(PlanError, match="libsvtav1"):
        plan_conversion(movie, EncodeSettings(video_codec="svt-av1"), available=frozenset())


def test_copy_into_incompatible_container_fails() -> None:
    info = make_info(video_stream(0, codec="hevc"), audio_stream(1, codec="opus"))
    with pytest.raises(PlanError, match="cannot hold hevc"):
        plan_conversion(info, EncodeSettings(container="webm", video_codec="copy"))


def test_compression_slider_maps_to_quality_range(movie: MediaInfo) -> None:
    best = plan_conversion(movie, EncodeSettings(video_codec="h264", compression=0))
    worst = plan_conversion(movie, EncodeSettings(video_codec="h264", compression=100))
    assert best.video is not None and worst.video is not None
    assert (best.video.quality, worst.video.quality) == (16, 34)


def test_downscale_keeps_aspect_and_never_upscales(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", resolution="720"))
    assert plan.video is not None
    assert (plan.video.width, plan.video.height) == (1280, 720)
    assert plan.video.filters == ("scale=-2:720",)

    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", resolution="2160"))
    assert plan.video is not None
    assert plan.video.filters == ()


def test_portrait_video_scales_its_short_side() -> None:
    info = make_info(video_stream(0, rotation=-90), audio_stream(1))
    plan = plan_conversion(info, EncodeSettings(video_codec="h264", resolution="720"))
    assert plan.video is not None
    assert (plan.video.width, plan.video.height) == (720, 1280)
    assert plan.video.filters == ("scale=720:-2",)


def test_frame_rate_only_reduced(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", frame_rate="60"))
    assert plan.video is not None and plan.video.filters == ()
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", frame_rate="24"))
    assert plan.video is not None and plan.video.filters == ()
    info = make_info(video_stream(0, fps=59.94), audio_stream(1))
    plan = plan_conversion(info, EncodeSettings(video_codec="h264", frame_rate="30"))
    assert plan.video is not None and plan.video.filters == ("fps=30",)


def test_ten_bit_preserved_only_where_supported() -> None:
    info = make_info(video_stream(0, pix_fmt="yuv420p10le"), audio_stream(1))
    hevc = plan_conversion(info, EncodeSettings(video_codec="hevc"))
    h264 = plan_conversion(info, EncodeSettings(video_codec="h264"))
    flattened = plan_conversion(info, EncodeSettings(video_codec="hevc", preserve_10bit=False))
    assert hevc.video and hevc.video.pix_fmt == "yuv420p10le"
    assert h264.video and h264.video.pix_fmt == "yuv420p"
    assert flattened.video and flattened.video.pix_fmt == "yuv420p"


def test_auto_audio_uses_container_default(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(container="mp4", video_codec="h264"))
    assert [a.codec.key if a.codec else None for a in plan.audio] == ["aac", "aac"]
    assert plan.audio[0].bit_rate == 480_000
    assert plan.audio[1].bit_rate == 160_000


def test_copy_audio_falls_back_when_container_cannot_hold_it(movie: MediaInfo) -> None:
    settings = EncodeSettings(container="webm", video_codec="vp9", audio_codec="copy")
    plan = plan_conversion(movie, settings)
    assert all(a.codec is not None and a.codec.key == "opus" for a in plan.audio)
    assert any("cannot hold ac3" in w for w in plan.warnings)


def test_only_default_audio_kept_when_asked(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", keep_all_audio=False))
    assert [a.stream.index for a in plan.audio] == [1]


def test_no_audio_option(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", audio_codec="none"))
    assert plan.audio == []


def test_subtitles_per_container(movie: MediaInfo) -> None:
    mkv = plan_conversion(movie, EncodeSettings(container="mkv", video_codec="h264"))
    mp4 = plan_conversion(movie, EncodeSettings(container="mp4", video_codec="h264"))
    avi = plan_conversion(movie, EncodeSettings(container="avi", video_codec="mpeg4"))
    assert [(s.stream.index, s.codec) for s in mkv.subtitles] == [(3, "copy"), (4, "copy")]
    assert [(s.stream.index, s.codec) for s in mp4.subtitles] == [(3, "mov_text")]
    assert any("image-based" in w for w in mp4.warnings)
    assert avi.subtitles == []


def test_every_container_offers_compatible_codecs() -> None:
    for key in CONTAINERS:
        codecs = compatible_video_codecs(key)
        assert VIDEO_CODECS["copy"] in codecs
        assert len(codecs) >= 2
    webm = {c.key for c in compatible_video_codecs("webm")}
    assert webm == {"svt-av1", "av1", "vp9", "copy"}
