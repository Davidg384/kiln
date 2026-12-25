import dataclasses
from pathlib import Path

import pytest

from kiln.conversion.arguments import build_video_sample_args
from kiln.conversion.bflix import (
    ONLY_UNEXPORTABLE_SUBTITLES,
    SampleWindow,
    SizeCheck,
    VideoAction,
    decide,
    is_already_fine,
    larger_output_warning,
    plan_bflix_conversion,
    sample_windows,
)
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

SETTINGS = EncodeSettings(bflix=True, use_gpu=False)


def _aac(index: int = 1, **overrides: object) -> StreamInfo:
    return audio_stream(index, **{"codec": "aac", "channels": 2, "bit_rate": 160_000, **overrides})


def _episode(*streams: StreamInfo, path: str = "C:/videos/episode.mkv") -> MediaInfo:
    media_info = make_media_info(*streams, path=path)
    if path.endswith(".mp4"):
        return dataclasses.replace(media_info, format_name="mov,mp4,m4a,3gp,3g2,mj2")
    return media_info


@pytest.mark.parametrize(
    ("codec", "pix_fmt"),
    [("h264", "yuv420p"), ("h264", "yuvj420p"), ("av1", "yuv420p"), ("av1", "yuv420p10le")],
)
def test_playable_video_is_copied_unless_the_size_check_says_otherwise(
    codec: str, pix_fmt: str
) -> None:
    decision = decide(_episode(video_stream(0, codec=codec, pix_fmt=pix_fmt), _aac()), SETTINGS)
    assert decision.video is VideoAction.CHECK_SIZE
    assert decision.skip_reason is None


@pytest.mark.parametrize(
    ("codec", "pix_fmt"),
    [
        ("hevc", "yuv420p"),
        ("h264", "yuv420p10le"),
        ("h264", "yuv422p"),
        ("av1", "yuv444p"),
        ("av1", "yuv420p12le"),
        ("mpeg4", "yuv420p"),
        ("vp9", "yuv420p"),
    ],
)
def test_other_video_must_be_encoded_to_av1(codec: str, pix_fmt: str) -> None:
    decision = decide(_episode(video_stream(0, codec=codec, pix_fmt=pix_fmt), _aac()), SETTINGS)
    assert decision.video is VideoAction.ENCODE
    assert "can't play in Bflix" in decision.encode_reason


@pytest.mark.parametrize(
    ("resolution", "frame_rate", "fps", "expected"),
    [
        ("720", "source", 23.976, VideoAction.ENCODE),
        ("2160", "source", 23.976, VideoAction.CHECK_SIZE),
        ("source", "24", 23.976, VideoAction.CHECK_SIZE),
        ("source", "30", 59.94, VideoAction.ENCODE),
    ],
)
def test_a_real_resolution_or_frame_rate_change_means_encoding(
    resolution: str, frame_rate: str, fps: float, expected: VideoAction
) -> None:
    settings = dataclasses.replace(SETTINGS, resolution=resolution, frame_rate=frame_rate)
    decision = decide(_episode(video_stream(0, fps=fps), _aac()), settings)
    assert decision.video is expected


def test_one_audio_track_and_no_subtitles_make_a_plain_mp4() -> None:
    assert decide(_episode(video_stream(0), _aac()), SETTINGS).form == "mp4"
    assert decide(_episode(video_stream(0)), SETTINGS).form == "mp4"


@pytest.mark.parametrize(
    "streams",
    [
        (video_stream(0), _aac(1), _aac(2, language="jpn")),
        (video_stream(0), _aac(1), subtitle_stream(2)),
        (video_stream(0), _aac(1), subtitle_stream(2), subtitle_stream(3, "hdmv_pgs_subtitle")),
    ],
    ids=["two audio tracks", "text subtitles", "text and image subtitles"],
)
def test_several_audio_tracks_or_text_subtitles_make_a_dash_export(
    streams: tuple[StreamInfo, ...],
) -> None:
    assert decide(_episode(*streams), SETTINGS).form == "dash"


@pytest.mark.parametrize("image_codec", ["dvd_subtitle", "hdmv_pgs_subtitle"])
def test_a_file_with_only_image_subtitles_is_skipped(image_codec: str) -> None:
    media_info = _episode(video_stream(0), _aac(), subtitle_stream(2, image_codec))
    assert decide(media_info, SETTINGS).skip_reason == ONLY_UNEXPORTABLE_SUBTITLES


def test_image_subtitles_beside_text_ones_are_left_out_with_a_warning() -> None:
    media_info = _episode(
        video_stream(0),
        _aac(),
        subtitle_stream(2),
        subtitle_stream(3, "hdmv_pgs_subtitle"),
        StreamInfo(index=4, kind="subtitle", codec="dvd_subtitle", language="fre"),
    )
    decision = decide(media_info, SETTINGS)
    assert decision.skip_reason is None
    assert [stream.index for stream in decision.left_out] == [3, 4]
    plan = plan_bflix_conversion(media_info, SETTINGS, decision, encodes_video=False)
    assert [subtitle.stream.index for subtitle in plan.subtitles] == [2]
    assert [subtitle.codec for subtitle in plan.subtitles] == ["webvtt"]
    assert plan.warnings == [
        "Left out 2 track(s) that Bflix can't play: "
        "#3 eng (hdmv_pgs_subtitle), #4 fre (dvd_subtitle)"
    ]


def _image_subtitle(
    index: int, codec: str = "hdmv_pgs_subtitle", language: str = "eng"
) -> StreamInfo:
    return StreamInfo(index=index, kind="subtitle", codec=codec, language=language)


@pytest.mark.parametrize("image_codec", ["dvd_subtitle", "hdmv_pgs_subtitle"])
def test_image_subtitles_in_an_installed_language_are_read_with_ocr(image_codec: str) -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2, image_codec))
    decision = decide(media_info, SETTINGS, frozenset({"eng"}))

    assert decision.form == "dash" and decision.skip_reason is None
    assert [stream.index for stream in decision.ocr_subtitles] == [2]
    assert decision.left_out == ()


def test_image_subtitles_without_a_language_are_read_as_english() -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2, language=""))
    assert decide(media_info, SETTINGS, frozenset({"eng"})).ocr_subtitles


def test_ocr_uses_tesseract_language_names() -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2, language="fre"))
    assert decide(media_info, SETTINGS, frozenset({"fra"})).ocr_subtitles


def test_image_subtitles_in_a_missing_language_are_left_out_naming_the_language() -> None:
    media_info = _episode(
        video_stream(0),
        _aac(),
        _image_subtitle(2),
        _image_subtitle(3, "dvd_subtitle", language="jpn"),
        _image_subtitle(4, "dvb_subtitle"),
    )
    decision = decide(media_info, SETTINGS, frozenset({"eng"}))

    assert [stream.index for stream in decision.ocr_subtitles] == [2]
    assert [stream.index for stream in decision.left_out] == [3, 4]
    assert decision.left_out_warning == (
        "Left out 2 track(s) that Bflix can't play: #3 jpn (dvd_subtitle), "
        "#4 eng (dvb_subtitle). Install Tesseract language data for jpn to read them with OCR"
    )


def test_a_file_whose_image_subtitles_ocr_cannot_read_is_still_skipped() -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2, language="jpn"))
    decision = decide(media_info, SETTINGS, frozenset({"eng"}))
    assert decision.skip_reason == ONLY_UNEXPORTABLE_SUBTITLES


def test_plan_lists_subtitles_read_with_ocr_in_stream_order() -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2), subtitle_stream(3))
    decision = decide(media_info, SETTINGS, frozenset({"eng"}))
    ocr_file = Path("C:/temp/subtitle-2.vtt")

    before_ocr = plan_bflix_conversion(media_info, SETTINGS, decision, encodes_video=False)
    after_ocr = plan_bflix_conversion(
        media_info, SETTINGS, decision, encodes_video=False, ocr_files={2: ocr_file}
    )

    assert [(s.stream.index, s.codec, s.text_file) for s in before_ocr.subtitles] == [
        (2, "webvtt", None),
        (3, "webvtt", None),
    ]
    assert [s.text_file for s in after_ocr.subtitles] == [ocr_file, None]
    assert after_ocr.warnings == []


def test_plan_leaves_out_subtitles_ocr_found_empty() -> None:
    media_info = _episode(video_stream(0), _aac(), _image_subtitle(2), subtitle_stream(3))
    decision = decide(media_info, SETTINGS, frozenset({"eng"}))

    plan = plan_bflix_conversion(media_info, SETTINGS, decision, encodes_video=False, ocr_files={})

    assert [subtitle.stream.index for subtitle in plan.subtitles] == [3]
    assert plan.warnings == [
        "1 image-based subtitle track(s) had no subtitles in them to read and were left out."
    ]


def test_a_second_video_track_is_left_out_with_a_warning() -> None:
    media_info = _episode(video_stream(0), _aac(), video_stream(2, codec="mjpeg"))
    decision = decide(media_info, SETTINGS)
    assert [stream.index for stream in decision.left_out] == [2]
    assert decision.left_out_warning is not None and "#2" in decision.left_out_warning


def test_aac_is_copied_and_other_audio_is_encoded_in_layouts_browsers_play() -> None:
    media_info = _episode(
        video_stream(0),
        _aac(1),
        audio_stream(2, codec="ac3", channels=6),
        audio_stream(3, codec="truehd", channels=8),
    )
    plan = plan_bflix_conversion(media_info, SETTINGS, decide(media_info, SETTINGS), False)
    copied, surround, seven_one = plan.audio
    assert copied.is_copy
    for encoded in (surround, seven_one):
        assert encoded.codec is not None and encoded.codec.key == "aac"
        assert encoded.codec.channel_layouts == "5.1|5.0|4.0|3.0|stereo|mono"
        assert encoded.bit_rate == 480_000


@pytest.mark.parametrize("form", ["mp4", "dash"])
def test_plan_copies_or_encodes_video_as_decided(form: str) -> None:
    streams = [video_stream(0), _aac(1)] + ([_aac(2)] if form == "dash" else [])
    media_info = _episode(*streams)
    decision = decide(media_info, SETTINGS)
    assert decision.form == form

    copied = plan_bflix_conversion(media_info, SETTINGS, decision, encodes_video=False)
    assert copied.container.key == form
    assert copied.video is not None and copied.video.encoder is None
    assert copied.warnings == []

    encoded = plan_bflix_conversion(media_info, SETTINGS, decision, encodes_video=True)
    assert encoded.video is not None and encoded.video.encoder is not None
    assert encoded.video.encoder.name == "libsvtav1"


def test_encoding_uses_the_nvidia_av1_encoder_when_the_gpu_is_on() -> None:
    media_info = _episode(video_stream(0, codec="hevc"), _aac())
    settings = dataclasses.replace(SETTINGS, use_gpu=True)
    plan = plan_bflix_conversion(
        media_info, settings, decide(media_info, settings), True, frozenset({"av1_nvenc"})
    )
    assert plan.uses_gpu and plan.video is not None and plan.video.encoder is not None
    assert plan.video.encoder.name == "av1_nvenc"


def test_encoded_10_bit_video_stays_10_bit_4_2_0() -> None:
    media_info = _episode(video_stream(0, codec="hevc", pix_fmt="yuv422p10le"), _aac())
    plan = plan_bflix_conversion(media_info, SETTINGS, decide(media_info, SETTINGS), True)
    assert plan.video is not None and plan.video.pix_fmt == "yuv420p10le"


@pytest.mark.parametrize(
    ("sample_bytes", "worth_encoding"),
    [(799, True), (800, True), (801, False), (1000, False), (1200, False)],
)
def test_encoding_needs_a_saving_of_at_least_the_threshold(
    sample_bytes: int, worth_encoding: bool
) -> None:
    assert SizeCheck(sample_bytes, 1000).is_worth_encoding(20) is worth_encoding


def test_the_threshold_is_a_setting() -> None:
    check = SizeCheck(700, 1000)
    assert check.is_worth_encoding(30)
    assert not check.is_worth_encoding(31)


def test_size_check_outcomes() -> None:
    assert SizeCheck(960, 1000).outcome(False) == "Copied video: AV1 would save only 4%"
    assert SizeCheck(1100, 1000).outcome(False) == "Copied video: AV1 would be 10% larger"
    assert SizeCheck(650, 1000).outcome(True) == "Encoded video to AV1: saves about 35%"
    assert not SizeCheck(0, 0).is_worth_encoding(20)


def test_short_videos_are_checked_whole_and_long_ones_in_three_samples() -> None:
    assert sample_windows(179.0) == [SampleWindow(0.0, 179.0)]
    assert sample_windows(1000.0) == [
        SampleWindow(190.0, 20.0),
        SampleWindow(490.0, 20.0),
        SampleWindow(790.0, 20.0),
    ]


def _plain_mp4(*streams: StreamInfo) -> MediaInfo:
    return _episode(*streams, path="C:/videos/episode.mp4")


@pytest.mark.parametrize(
    ("media_info", "index_first", "expected"),
    [
        (_plain_mp4(video_stream(0), _aac()), True, True),
        (_plain_mp4(video_stream(0)), True, True),
        (_plain_mp4(video_stream(0), _aac()), False, False),
        (_episode(video_stream(0), _aac()), True, False),
        (_plain_mp4(video_stream(0), audio_stream(1, codec="ac3")), True, False),
        (_plain_mp4(video_stream(0), _aac(1), _aac(2)), True, False),
        (_plain_mp4(video_stream(0, codec="hevc"), _aac()), True, False),
    ],
    ids=[
        "plain mp4",
        "no audio",
        "index last",
        "mkv",
        "ac3 audio",
        "two audio tracks",
        "hevc",
    ],
)
def test_already_fine(media_info: MediaInfo, index_first: bool, expected: bool) -> None:
    decision = decide(media_info, SETTINGS)
    assert is_already_fine(media_info, decision, index_first) is expected


def test_larger_output_warning() -> None:
    hevc = video_stream(0, codec="hevc")
    assert larger_output_warning(hevc, 1000, 1000) is None
    assert larger_output_warning(hevc, 1000, 1120) == (
        "The AV1 video is about 12% larger than the source's HEVC video"
    )


def test_size_check_samples_use_the_real_encoder_without_audio() -> None:
    media_info = _episode(video_stream(0), _aac(1), _aac(2))
    plan = plan_bflix_conversion(media_info, SETTINGS, decide(media_info, SETTINGS), True)
    args = build_video_sample_args(
        "ffmpeg", media_info, plan, 190.0, 20.0, Path("C:/temp/sample-0.mp4")
    )
    assert args[args.index("-ss") + 1] == "190.000"
    assert args[args.index("-t") + 1] == "20.000"
    assert args.index("-ss") < args.index("-i")
    assert args[args.index("-map") + 1] == "0:0" and args.count("-map") == 1
    assert {"-an", "-sn", "-dn"} <= set(args)
    assert args[args.index("-c:v") + 1] == "libsvtav1"
    assert "-g" in args
    assert args[-1] == str(Path("C:/temp/sample-0.mp4"))
