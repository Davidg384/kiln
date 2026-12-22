"""Human-readable sizes, durations, frame rates and size changes."""

_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")
_MISSING_VALUE = "—"


def format_size(num_bytes: float | None) -> str:
    if num_bytes is None:
        return _MISSING_VALUE
    value = float(num_bytes)
    for unit in _SIZE_UNITS:
        if abs(value) < 1024 or unit == _SIZE_UNITS[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return _MISSING_VALUE
    hours, seconds_after_hours = divmod(round(seconds), 3600)
    minutes, remaining_seconds = divmod(seconds_after_hours, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{remaining_seconds:02d}"
    return f"{minutes}:{remaining_seconds:02d}"


def format_frame_rate(fps: float | None) -> str:
    if not fps:
        return _MISSING_VALUE
    return f"{fps:.3f}".rstrip("0").rstrip(".") + " fps"


def format_size_change(source_bytes: int, output_bytes: int) -> str:
    if source_bytes <= 0:
        return ""
    percent_change = (output_bytes - source_bytes) / source_bytes * 100
    sign = "+" if percent_change > 0 else "−"
    return f"{sign}{abs(percent_change):.0f}%"
