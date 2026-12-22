import pytest

from kiln.ffmpeg.probe import MediaInfo
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream


@pytest.fixture
def movie() -> MediaInfo:
    return make_media_info(
        video_stream(0),
        audio_stream(1),
        audio_stream(2, codec="aac", channels=2, bit_rate=192_000, language="jpn"),
        subtitle_stream(3),
        subtitle_stream(4, "hdmv_pgs_subtitle"),
    )
