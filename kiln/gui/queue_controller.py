"""Runs queued items one after another and reports overall progress."""

import time

from PySide6.QtCore import QObject, QThreadPool, Signal

from kiln.core.formatting import format_duration, format_size
from kiln.core.job import JobContext, JobRequest, JobResult
from kiln.core.queue_item import ItemStatus, QueueItem
from kiln.core.settings import EncodeSettings, OutputSettings
from kiln.gui.queue_model import QueueModel
from kiln.gui.workers import JobTask


def _weight(item: QueueItem) -> float:
    if item.info and item.info.duration:
        return item.info.duration
    return max(item.size / 1_000_000, 1.0)


class QueueController(QObject):
    running_changed = Signal(bool)
    overall_progress = Signal(float, str)
    log = Signal(str)
    finished = Signal(int, int)

    def __init__(self, model: QueueModel) -> None:
        super().__init__()
        self._model = model
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(1)
        self._context: JobContext | None = None
        self._encode = EncodeSettings()
        self._output = OutputSettings()
        self._task: JobTask | None = None
        self._current: QueueItem | None = None
        self._processed: list[QueueItem] = []
        self._stop_requested = False
        self._started_at = 0.0

    @property
    def is_running(self) -> bool:
        return self._current is not None

    def start(self, context: JobContext, encode: EncodeSettings, output: OutputSettings) -> None:
        if self.is_running:
            return
        self._context, self._encode, self._output = context, encode, output
        self._processed = []
        self._stop_requested = False
        self._started_at = time.monotonic()
        if self._start_next():
            self.running_changed.emit(True)

    def stop(self) -> None:
        self._stop_requested = True
        if self._task is not None:
            self._task.cancel_event.set()

    def wait(self) -> None:
        self._pool.waitForDone()

    def _start_next(self) -> bool:
        item = None if self._stop_requested else self._model.next_ready()
        if item is None or item.info is None or self._context is None:
            return False
        request = JobRequest(
            info=item.info,
            encode=self._encode,
            output=self._output,
            source_root=item.source_root,
            selected_tracks=item.selected_tracks,
        )
        item.status = ItemStatus.PROCESSING
        item.progress = 0.0
        item.message = "Starting"
        self._model.refresh(item)
        self._current = item
        self._task = JobTask(item.id, request, self._context)
        self._task.signals.progress.connect(self._on_progress)
        self._task.signals.finished.connect(self._on_finished)
        self.log.emit(f"▶ {item.source}")
        self._pool.start(self._task)
        return True

    def _on_progress(self, item_id: int, fraction: float, message: str) -> None:
        item = self._current
        if item is None or item.id != item_id:
            return
        item.progress = fraction
        item.message = message
        self._model.refresh(item)
        self._emit_overall()

    def _on_finished(self, item_id: int, result: JobResult) -> None:
        item = self._current
        if item is None or item.id != item_id:
            return
        self._apply_result(item, result)
        self._model.refresh(item)
        self._processed.append(item)
        self._current = None
        self._task = None
        if not self._start_next():
            self._finish()
        else:
            self._emit_overall()

    def _apply_result(self, item: QueueItem, result: JobResult) -> None:
        for warning in result.warnings:
            self.log.emit(f"  ⚠ {warning}")
        if result.cancelled:
            item.status, item.message = ItemStatus.CANCELLED, "Cancelled"
            self.log.emit("  ✖ Cancelled")
            return
        if result.error:
            item.status, item.message = ItemStatus.FAILED, result.error
            self.log.emit(f"  ✖ {result.error}")
            if result.log and result.log != result.error:
                self.log.emit(result.log)
            return
        item.status = ItemStatus.DONE
        item.progress = 1.0
        item.outputs = result.outputs
        item.output_size = sum(p.stat().st_size for p in result.outputs if p.is_file())
        item.message = "Done · source deleted" if result.source_deleted else "Done"
        for path in result.outputs:
            self.log.emit(f"  ✔ {path}")
        self.log.emit(f"  {format_size(item.size)} → {format_size(item.output_size)}")

    def _emit_overall(self) -> None:
        pending = [i for i in self._model.items if i.status is ItemStatus.READY]
        current = [self._current] if self._current else []
        total = sum(_weight(i) for i in [*self._processed, *current, *pending])
        done = sum(_weight(i) for i in self._processed)
        if self._current:
            done += _weight(self._current) * self._current.progress
        fraction = done / total if total else 0.0
        elapsed = time.monotonic() - self._started_at
        position = len(self._processed) + 1
        text = f"File {position} of {position + len(pending)}"
        if self._current:
            text += f" · {self._current.source.name}"
        if fraction > 0.01:
            text += f" · ETA {format_duration(elapsed / fraction - elapsed)}"
        self.overall_progress.emit(fraction, text)

    def _finish(self) -> None:
        done = sum(1 for i in self._processed if i.status is ItemStatus.DONE)
        failed = sum(1 for i in self._processed if i.status is ItemStatus.FAILED)
        elapsed = format_duration(time.monotonic() - self._started_at)
        self.log.emit(f"Queue finished in {elapsed}: {done} done, {failed} failed")
        self.overall_progress.emit(1.0 if not self._stop_requested else 0.0, "")
        self.running_changed.emit(False)
        self.finished.emit(done, failed)
