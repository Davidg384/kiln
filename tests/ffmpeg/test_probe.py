from pathlib import Path

from kiln.ffmpeg.probe import parse_probe_output


def test_parse_probe_output() -> None:
    probe_data = {
        "format": {"duration": "12.5", "bit_rate": "4000000", "format_name": "matroska,webm"},
        "streams": [
            {
                "index": 0,
                "codec_type": "video",
                "codec_name": "hevc",
                "width": 3840,
                "height": 2160,
                "avg_frame_rate": "24000/1001",
                "pix_fmt": "yuv420p10le",
                "side_data_list": [{"rotation": 90}],
                "tags": {"BPS-eng": "3500000"},
            },
            {
                "index": 1,
                "codec_type": "audio",
                "codec_name": "eac3",
                "channels": 6,
                "tags": {"language": "und", "title": "Surround"},
                "disposition": {"default": 1},
            },
        ],
    }
    media_info = parse_probe_output(Path("x.mkv"), 1000, probe_data)
    video = media_info.video_stream
    assert video is not None
    assert video.bit_rate == 3_500_000
    assert round(video.fps, 3) == 23.976
    assert video.is_10bit
    assert video.display_size == (2160, 3840)
    audio = media_info.audio_streams[0]
    assert audio.language == "" and audio.title == "Surround" and audio.is_default
    assert media_info.is_mkv and media_info.duration == 12.5


def test_video_bit_rate_derived_from_total() -> None:
    probe_data = {
        "format": {"duration": "10", "bit_rate": "5000000"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264"},
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "bit_rate": "1000000"},
        ],
    }
    media_info = parse_probe_output(Path("x.mp4"), 1000, probe_data)
    assert media_info.video_bit_rate() == 4_000_000


def test_forced_subtitles_are_flagged() -> None:
    probe_data = {
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264"},
            {
                "index": 1,
                "codec_type": "subtitle",
                "codec_name": "ass",
                "disposition": {"forced": 1},
            },
            {
                "index": 2,
                "codec_type": "subtitle",
                "codec_name": "ass",
                "disposition": {"forced": 0},
            },
        ],
    }
    subtitles = parse_probe_output(Path("x.mkv"), 1000, probe_data).subtitle_streams
    assert [stream.is_forced for stream in subtitles] == [True, False]
