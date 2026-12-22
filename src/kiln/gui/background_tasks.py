"""Background tasks run on QThreadPool, reporting back through queued signals."""

import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from kiln.ffmpeg.executables import FFmpegTools, list_compiled_encoders
from kiln.ffmpeg.gpu import detect_nvidia_gpu
from kiln.ffmpeg.probe import ProbeError, probe_media_file
from kiln.jobs.job import JobContext, JobRequest, JobResult, run_job
from kiln.ocr.tools import locate_ocr_tools


class ProbeSignals(QObject):
    finished = Signal(int, object, str)


class ProbeTask(QRunnable):
    def __init__(self, ffprobe_path: str, item_id: int, path: Path) -> None:
        super().__init__()
        self.signals = ProbeSignals()
        self._ffprobe_path = ffprobe_path
        self._item_id = item_id
        self._path = path

    def run(self) -> None:
        try:
            media_info = probe_media_file(self._ffprobe_path, self._path)
        except (ProbeError, OSError) as exc:
            self.signals.finished.emit(self._item_id, None, str(exc))
            return
        self.signals.finished.emit(self._item_id, media_info, "")


class EncoderDetectionSignals(QObject):
    finished = Signal(object, object)


class EncoderDetectionTask(QRunnable):
    """Lists FFmpeg's encoders and test-drives the NVENC ones."""

    def __init__(self, tools: FFmpegTools | None) -> None:
        super().__init__()
        self.signals = EncoderDetectionSignals()
        self._tools = tools

    def run(self) -> None:
        ffmpeg_path = self._tools.ffmpeg_path if self._tools else None
        compiled_encoders = list_compiled_encoders(ffmpeg_path) if ffmpeg_path else frozenset()
        gpu_info = detect_nvidia_gpu(ffmpeg_path, compiled_encoders)
        self.signals.finished.emit(gpu_info, compiled_encoders)


class OcrDetectionSignals(QObject):
    finished = Signal(object)


class OcrDetectionTask(QRunnable):
    """Finds seconv and Tesseract and lists Tesseract's languages."""

    def __init__(self, custom_directory: str) -> None:
        super().__init__()
        self.signals = OcrDetectionSignals()
        self._custom_directory = custom_directory

    def run(self) -> None:
        self.signals.finished.emit(locate_ocr_tools(self._custom_directory))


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

    def _report_progress(self, fraction: float, message: str) -> None:
        self.signals.progress.emit(self._item_id, fraction, message)

    def run(self) -> None:
        try:
            result = run_job(self._request, self._context, self._report_progress, self.cancel_event)
        except Exception as exc:
            result = JobResult(error=f"Unexpected error: {exc}")
        self.signals.finished.emit(self._item_id, result)
