"""Background tasks run on QThreadPool, reporting back through queued signals."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from kiln.core.ffmpeg_tools import FFmpegTools, available_encoders
from kiln.core.gpu import detect_nvidia_gpu
from kiln.core.job import JobContext, JobRequest, JobResult, run_job
from kiln.core.media_info import ProbeError, probe


class ProbeSignals(QObject):
    finished = Signal(int, object, str)


class ProbeTask(QRunnable):
    def __init__(self, ffprobe: str, item_id: int, path: Path) -> None:
        super().__init__()
        self.signals = ProbeSignals()
        self._ffprobe = ffprobe
        self._item_id = item_id
        self._path = path

    def run(self) -> None:
        try:
            info = probe(self._ffprobe, self._path)
        except (ProbeError, OSError) as exc:
            self.signals.finished.emit(self._item_id, None, str(exc))
            return
        self.signals.finished.emit(self._item_id, info, "")


class EnvironmentSignals(QObject):
    finished = Signal(object, object)


class EnvironmentTask(QRunnable):
    """Lists FFmpeg's encoders and test-drives the NVENC ones."""

    def __init__(self, tools: FFmpegTools | None) -> None:
        super().__init__()
        self.signals = EnvironmentSignals()
        self._tools = tools

    def run(self) -> None:
        ffmpeg = self._tools.ffmpeg if self._tools else None
        encoders = available_encoders(ffmpeg) if ffmpeg else frozenset()
        self.signals.finished.emit(detect_nvidia_gpu(ffmpeg, encoders), encoders)


class JobSignals(QObject):
    progress = Signal(int, float, str)
    finished = Signal(int, object)


class JobTask(QRunnable):
    def __init__(self, item_id: int, request: JobRequest, context: JobContext) -> None:
        super().__init__()
        self.signals = JobSignals()
        self.cancel_event = threading.Event()
        self._item_id = item_id
        self._request = request
        self._context = context

    def run(self) -> None:
        try:
            result = run_job(
                self._request,
                self._context,
                lambda fraction, text: self.signals.progress.emit(self._item_id, fraction, text),
                self.cancel_event,
            )
        except Exception as exc:
            result = JobResult(error=f"Unexpected error: {exc}")
        self.signals.finished.emit(self._item_id, result)
