"""Running FFmpeg while reporting progress from ``-progress pipe:1``."""

import subprocess
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from kiln.ffmpeg.executables import HIDDEN_WINDOW_FLAGS

_STDERR_TAIL_LINES = 40
_CANCEL_POLL_SECONDS = 0.25


@dataclass(frozen=True)
class FFmpegProgress:
    seconds: float
    speed: float | None
    fps: float | None


@dataclass(frozen=True)
class FFmpegRunResult:
    returncode: int
    cancelled: bool
    error_output: str

    @property
    def succeeded(self) -> bool:
        return self.returncode == 0 and not self.cancelled

    def last_error_line(self) -> str:
        lines = [line for line in self.error_output.splitlines() if line.strip()]
        return lines[-1] if lines else f"FFmpeg exited with code {self.returncode}"


def _parse_progress_number(text: str) -> float | None:
    try:
        return float(text.strip().rstrip("x"))
    except ValueError:
        return None


class ProgressParser:
    """Collects ``key=value`` lines and returns an FFmpegProgress at the end of each block."""

    def __init__(self) -> None:
        self._block_values: dict[str, str] = {}

    def feed(self, line: str) -> FFmpegProgress | None:
        key, separator, value = line.strip().partition("=")
        if not separator:
            return None
        if key != "progress":
            self._block_values[key] = value
            return None
        microseconds = _parse_progress_number(
            self._block_values.get("out_time_us", "")
        ) or _parse_progress_number(self._block_values.get("out_time_ms", ""))
        return FFmpegProgress(
            seconds=max(0.0, (microseconds or 0.0) / 1_000_000),
            speed=_parse_progress_number(self._block_values.get("speed", "")),
            fps=_parse_progress_number(self._block_values.get("fps", "")),
        )


def run_ffmpeg(
    args: list[str],
    on_progress: Callable[[FFmpegProgress], None],
    cancel_event: threading.Event,
) -> FFmpegRunResult:
    process = subprocess.Popen(
        args,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=HIDDEN_WINDOW_FLAGS,
    )
    stderr_tail: deque[str] = deque(maxlen=_STDERR_TAIL_LINES)
    stderr_reader = threading.Thread(
        target=lambda: stderr_tail.extend(process.stderr or []), daemon=True
    )
    stderr_reader.start()
    cancel_watcher = threading.Thread(
        target=kill_when_cancelled, args=(process, cancel_event), daemon=True
    )
    cancel_watcher.start()

    parser = ProgressParser()
    assert process.stdout is not None
    for line in process.stdout:
        if (progress := parser.feed(line)) is not None:
            on_progress(progress)
    returncode = process.wait()
    stderr_reader.join(timeout=5)
    cancelled = returncode != 0 and cancel_event.is_set()
    return FFmpegRunResult(returncode, cancelled, "".join(stderr_tail).strip())


def kill_when_cancelled(process: subprocess.Popen[str], cancel_event: threading.Event) -> None:
    while process.poll() is None:
        if cancel_event.wait(_CANCEL_POLL_SECONDS):
            process.kill()
            return
