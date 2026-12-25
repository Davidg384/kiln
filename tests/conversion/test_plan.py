from pathlib import Path

import pytest

from kiln.conversion.codecs import CONTAINERS, VIDEO_CODECS, compatible_video_codecs
from kiln.conversion.plan import PlanError, plan_conversion
from kiln.ffmpeg.probe import MediaInfo
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info, video_stream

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
    assert any("no NVIDIA encoder" in warning for warning in plan.warnings)


def test_missing_cpu_encoder_is_reported(movie: MediaInfo) -> None:
    with pytest.raises(PlanError, match="libsvtav1"):
        plan_conversion(
            movie, EncodeSettings(video_codec="svt-av1"), available_encoders=frozenset()
        )


def test_copy_into_incompatible_container_fails() -> None:
    media_info = make_media_info(video_stream(0, codec="hevc"), audio_stream(1, codec="opus"))
    with pytest.raises(PlanError, match="cannot hold hevc"):
        plan_conversion(media_info, EncodeSettings(container="webm", video_codec="copy"))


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
    media_info = make_media_info(video_stream(0, rotation=-90), audio_stream(1))
    plan = plan_conversion(media_info, EncodeSettings(video_codec="h264", resolution="720"))
    assert plan.video is not None
    assert (plan.video.width, plan.video.height) == (720, 1280)
    assert plan.video.filters == ("scale=720:-2",)


def test_frame_rate_only_reduced(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", frame_rate="60"))
    assert plan.video is not None and plan.video.filters == ()
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", frame_rate="24"))
    assert plan.video is not None and plan.video.filters == ()
    media_info = make_media_info(video_stream(0, fps=59.94), audio_stream(1))
    plan = plan_conversion(media_info, EncodeSettings(video_codec="h264", frame_rate="30"))
    assert plan.video is not None and plan.video.filters == ("fps=30",)


def test_ten_bit_preserved_only_where_supported() -> None:
    media_info = make_media_info(video_stream(0, pix_fmt="yuv420p10le"), audio_stream(1))
    hevc = plan_conversion(media_info, EncodeSettings(video_codec="hevc"))
    h264 = plan_conversion(media_info, EncodeSettings(video_codec="h264"))
    flattened = plan_conversion(
        media_info, EncodeSettings(video_codec="hevc", preserve_10bit=False)
    )
    assert hevc.video and hevc.video.pix_fmt == "yuv420p10le"
    assert h264.video and h264.video.pix_fmt == "yuv420p"
    assert flattened.video and flattened.video.pix_fmt == "yuv420p"


def test_auto_audio_uses_container_default(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(container="mp4", video_codec="h264"))
    assert [audio.codec.key if audio.codec else None for audio in plan.audio] == ["aac", "aac"]
    assert plan.audio[0].bit_rate == 480_000
    assert plan.audio[1].bit_rate == 160_000


def test_copy_audio_falls_back_when_container_cannot_hold_it(movie: MediaInfo) -> None:
    settings = EncodeSettings(container="webm", video_codec="vp9", audio_codec="copy")
    plan = plan_conversion(movie, settings)
    assert all(audio.codec is not None and audio.codec.key == "opus" for audio in plan.audio)
    assert any("cannot hold ac3" in warning for warning in plan.warnings)


def test_only_default_audio_kept_when_asked(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", keep_all_audio=False))
    assert [audio.stream.index for audio in plan.audio] == [1]


def test_no_audio_option(movie: MediaInfo) -> None:
    plan = plan_conversion(movie, EncodeSettings(video_codec="h264", audio_codec="none"))
    assert plan.audio == []


def test_subtitles_per_container(movie: MediaInfo) -> None:
    mkv = plan_conversion(movie, EncodeSettings(container="mkv", video_codec="h264"))
    mp4 = plan_conversion(movie, EncodeSettings(container="mp4", video_codec="h264"))
    avi = plan_conversion(movie, EncodeSettings(container="avi", video_codec="mpeg4"))
    assert [(subtitle.stream.index, subtitle.codec) for subtitle in mkv.subtitles] == [
        (3, "copy"),
        (4, "copy"),
    ]
    assert [(subtitle.stream.index, subtitle.codec) for subtitle in mp4.subtitles] == [
        (3, "mov_text")
    ]
    assert any("image-based" in warning for warning in mp4.warnings)
    assert avi.subtitles == []


@pytest.mark.parametrize(("container", "codec"), [("mp4", "mov_text"), ("dash", "webvtt")])
def test_image_subtitles_become_text_when_ocr_reads_their_language(
    movie: MediaInfo, container: str, codec: str
) -> None:
    settings = EncodeSettings(container=container, video_codec="h264")
    text_file = Path("C:/ocr/subtitle-4.vtt")
    planned = plan_conversion(movie, settings, ocr_languages=frozenset({"eng"}))
    read = plan_conversion(
        movie, settings, ocr_languages=frozenset({"eng"}), ocr_files={4: text_file}
    )

    assert [(s.stream.index, s.codec, s.text_file) for s in read.subtitles][1] == (
        4,
        codec,
        text_file,
    )
    assert [stream.index for stream in planned.subtitles_read_with_ocr] == [4]
    assert not any("image-based" in warning for warning in read.warnings)


def test_image_subtitles_ocr_found_empty_are_left_out(movie: MediaInfo) -> None:
    settings = EncodeSettings(container="dash", video_codec="h264")
    plan = plan_conversion(movie, settings, ocr_languages=frozenset({"eng"}), ocr_files={})

    assert [subtitle.stream.index for subtitle in plan.subtitles] == [3]
    assert "1 image-based subtitle track(s) had no subtitles in them" in plan.warnings[-1]


def test_mkv_keeps_image_subtitles_without_ocr(movie: MediaInfo) -> None:
    plan = plan_conversion(
        movie, EncodeSettings(container="mkv", video_codec="h264"), ocr_languages=frozenset({"eng"})
    )
    assert plan.subtitles_read_with_ocr == []


@pytest.mark.parametrize(
    ("ocr_languages", "hint"),
    [
        (None, "Install seconv and Tesseract to read them as text with OCR."),
        (frozenset({"fra"}), "Install Tesseract language data for eng to read them."),
    ],
    ids=["no OCR", "missing language"],
)
def test_left_out_image_subtitles_say_how_to_read_them(
    movie: MediaInfo, ocr_languages: frozenset[str] | None, hint: str
) -> None:
    plan = plan_conversion(
        movie, EncodeSettings(container="dash", video_codec="h264"), ocr_languages=ocr_languages
    )
    assert (
        "1 image-based subtitle track(s) cannot be stored in DASH export (MP4) and were left out. "
        + hint
    ) in plan.warnings


def test_every_container_offers_compatible_codecs() -> None:
    for container_key in CONTAINERS:
        codecs = compatible_video_codecs(container_key)
        assert VIDEO_CODECS["copy"] in codecs
        assert len(codecs) >= 2
    webm_codecs = {codec.key for codec in compatible_video_codecs("webm")}
    assert webm_codecs == {"svt-av1", "av1", "vp9", "copy"}
