from kiln.formatting import format_duration, format_frame_rate, format_size, format_size_change


def test_format_size() -> None:
    assert format_size(512) == "512 B"
    assert format_size(1536) == "1.50 KB"
    assert format_size(None) == "—"


def test_format_duration() -> None:
    assert format_duration(3725) == "1:02:05"
    assert format_duration(65) == "1:05"


def test_format_size_change() -> None:
    assert format_size_change(100, 40) == "−60%"
    assert format_size_change(100, 150) == "+50%"


def test_format_frame_rate() -> None:
    assert format_frame_rate(24000 / 1001) == "23.976 fps"
    assert format_frame_rate(25.0) == "25 fps"
    assert format_frame_rate(29.97) == "29.97 fps"
    assert format_frame_rate(0.0) == "—"
