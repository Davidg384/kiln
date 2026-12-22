"""Running FFmpeg while reporting progress from ``-progress pipe:1``."""

import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from kiln.core.ffmpeg_tools import NO_WINDOW

_STDERR_TAIL_LINES = 40


@dataclass(frozen=True)
class Progress:
    seconds: float
    speed: float | None
    fps: float | None


@dataclass(frozen=True)
class RunResult:
    returncode: int
    cancelled: bool
    error_output: str

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.cancelled


def _parse_float(text: str) -> float | None:
    try:
        return float(text.strip().rstrip("x"))
    except ValueError:
        return None


class ProgressParser:
    """Accumulates ``key=value`` lines and yields a Progress at each block's end."""

    def __init__(self) -> None:
        self._fields: dict[str, str] = {}

    def feed(self, line: str) -> Progress | None:
        key, sep, value = line.strip().partition("=")
        if not sep:
            return None
        if key != "progress":
            self._fields[key] = value
            return None
        microseconds = _parse_float(self._fields.get("out_time_us", "")) or _parse_float(
            self._fields.get("out_time_ms", "")
        )
        return Progress(
            seconds=max(0.0, (microseconds or 0.0) / 1_000_000),
            speed=_parse_float(self._fields.get("speed", "")),
            fps=_parse_float(self._fields.get("fps", "")),
        )


def run_ffmpeg(
    args: list[str],
    on_progress: Callable[[Progress], None],
    cancel_event: threading.Event,
) -> RunResult:
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=NO_WINDOW,
    )
    stderr_tail: deque[str] = deque(maxlen=_STDERR_TAIL_LINES)
    stderr_thread = threading.Thread(
        target=lambda: stderr_tail.extend(process.stderr or []), daemon=True
    )
    stderr_thread.start()
    watcher = threading.Thread(target=_kill_on_cancel, args=(process, cancel_event), daemon=True)
    watcher.start()

    parser = ProgressParser()
    assert process.stdout is not None
    for line in process.stdout:
        if (progress := parser.feed(line)) is not None:
            on_progress(progress)
    returncode = process.wait()
    stderr_thread.join(timeout=5)
    cancelled = returncode != 0 and cancel_event.is_set()
    return RunResult(returncode, cancelled, "".join(stderr_tail).strip())


def _kill_on_cancel(process: subprocess.Popen[str], cancel_event: threading.Event) -> None:
    while process.poll() is None:
        if cancel_event.wait(0.25):
            process.kill()
            return
