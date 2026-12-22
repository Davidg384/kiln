_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


def format_size(num_bytes: float | None) -> str:
    if num_bytes is None:
        return "—"
    value = float(num_bytes)
    for unit in _SIZE_UNITS:
        if abs(value) < 1024 or unit == _SIZE_UNITS[-1]:
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.2f} {unit}"
        value /= 1024
    raise AssertionError("unreachable")


def format_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "—"
    total = round(seconds)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_change(source_bytes: int, output_bytes: int) -> str:
    if source_bytes <= 0:
        return ""
    change = (output_bytes - source_bytes) / source_bytes * 100
    sign = "+" if change > 0 else "−"
    return f"{sign}{abs(change):.0f}%"
