from kiln.formatting import format_duration, format_size, format_size_change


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
