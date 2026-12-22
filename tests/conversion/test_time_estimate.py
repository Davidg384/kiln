import pytest

from kiln.conversion.plan import ConversionPlan, plan_conversion
from kiln.conversion.time_estimate import (
    COPY_BYTES_PER_SECOND,
    EncodeSpeeds,
    estimate_conversion_seconds,
    output_pixels,
)
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info, video_stream

MEDIA_INFO = make_media_info(video_stream(0), audio_stream(1))


def _plan(**settings: object) -> ConversionPlan:
    values: dict[str, object] = {"container": "mkv", "use_gpu": False, **settings}
    return plan_conversion(MEDIA_INFO, EncodeSettings(**values))  # type: ignore[arg-type]


def test_encoding_time_is_output_pixels_over_the_encoders_speed() -> None:
    plan = _plan(video_codec="h264", speed=2)
    assert plan.video is not None
    speeds = EncodeSpeeds({"libx264:medium": 100e6})
    seconds = estimate_conversion_seconds(plan, 600, 1_000_000, speeds)
    assert seconds == pytest.approx(output_pixels(plan.video, 600) / 100e6)


def test_faster_presets_are_assumed_faster_until_measured() -> None:
    speeds = EncodeSpeeds()
    times = [
        estimate_conversion_seconds(_plan(video_codec="svt-av1", speed=speed), 600, 0, speeds)
        for speed in range(5)
    ]
    assert times == sorted(times)
    assert times[0] == pytest.approx(times[2] / 4)


def test_copying_is_reading_the_source_at_disk_speed() -> None:
    plan = _plan(video_codec="copy", audio_codec="copy")
    seconds = estimate_conversion_seconds(plan, 600, 4_000_000_000, EncodeSpeeds())
    assert seconds == pytest.approx(4_000_000_000 / COPY_BYTES_PER_SECOND)


def test_measurements_replace_the_typical_speed_and_are_blended() -> None:
    plan = _plan(video_codec="h264", speed=2)
    assert plan.video is not None
    speeds = EncodeSpeeds()
    assert not speeds.is_measured(plan.video)

    speeds.record(plan.video, pixels=1000e6, seconds=10)
    assert speeds.is_measured(plan.video)
    assert speeds.pixel_rate(plan.video) == pytest.approx(100e6)
    speeds.record(plan.video, pixels=2000e6, seconds=10)
    assert speeds.pixel_rate(plan.video) == pytest.approx(150e6)


def test_very_short_encodes_are_not_counted() -> None:
    plan = _plan(video_codec="h264")
    assert plan.video is not None
    speeds = EncodeSpeeds()
    speeds.record(plan.video, pixels=1e6, seconds=0.5)
    assert speeds.pixel_rates == {}
