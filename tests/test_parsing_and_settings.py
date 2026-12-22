import json
from pathlib import Path

from kiln.core.formatting import format_change, format_duration, format_size
from kiln.core.media_info import parse_probe_output
from kiln.core.runner import ProgressParser
from kiln.core.settings import AppSettings, load_settings, save_settings


def test_progress_parser_emits_at_block_end() -> None:
    parser = ProgressParser()
    lines = ["frame=10", "fps=25.0", "out_time_us=2500000", "speed=1.5x", "progress=continue"]
    results = [parser.feed(line) for line in lines]
    assert results[:-1] == [None] * 4
    progress = results[-1]
    assert progress is not None
    assert (progress.seconds, progress.speed, progress.fps) == (2.5, 1.5, 25.0)


def test_progress_parser_tolerates_na_values() -> None:
    parser = ProgressParser()
    for line in ("out_time_us=N/A", "speed=N/A"):
        parser.feed(line)
    progress = parser.feed("progress=continue")
    assert progress is not None and progress.seconds == 0 and progress.speed is None


def test_parse_probe_output() -> None:
    data = {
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
    info = parse_probe_output(Path("x.mkv"), 1000, data)
    video = info.video
    assert video is not None
    assert video.bit_rate == 3_500_000
    assert round(video.fps, 3) == 23.976
    assert video.is_10bit
    assert video.display_size == (2160, 3840)
    audio = info.audio_streams[0]
    assert audio.language == "" and audio.title == "Surround" and audio.is_default
    assert info.is_mkv and info.duration == 12.5


def test_video_bit_rate_derived_from_total() -> None:
    data = {
        "format": {"duration": "10", "bit_rate": "5000000"},
        "streams": [
            {"index": 0, "codec_type": "video", "codec_name": "h264"},
            {"index": 1, "codec_type": "audio", "codec_name": "aac", "bit_rate": "1000000"},
        ],
    }
    info = parse_probe_output(Path("x.mp4"), 1000, data)
    assert info.video_bit_rate() == 4_000_000


def test_settings_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    settings = AppSettings()
    settings.encode.video_codec = "vp9"
    settings.output.delete_source = True
    save_settings(settings, path)
    assert load_settings(path) == settings


def test_settings_ignore_unknown_and_mistyped_values(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"encode": {"compression": "high", "bogus": 1}, "extra": True}))
    loaded = load_settings(path)
    assert loaded.encode.compression == AppSettings().encode.compression
    assert load_settings(tmp_path / "missing.json") == AppSettings()


def test_formatting() -> None:
    assert format_size(512) == "512 B"
    assert format_size(1536) == "1.50 KB"
    assert format_size(None) == "—"
    assert format_duration(3725) == "1:02:05"
    assert format_duration(65) == "1:05"
    assert format_change(100, 40) == "−60%"
    assert format_change(100, 150) == "+50%"
