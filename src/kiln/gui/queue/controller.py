"""Runs queued items one after another and reports overall progress."""

import time

from PySide6.QtCore import QObject, QThreadPool, Signal

from kiln.formatting import format_duration, format_size
from kiln.gui.background_tasks import JobTask
from kiln.gui.queue.model import QueueModel
from kiln.jobs.job import JobContext, JobRequest, JobResult
from kiln.jobs.queue_item import QueueItem, QueueItemStatus
from kiln.settings import EncodeSettings, OutputSettings

_MIN_PROGRESS_TO_EXTRAPOLATE = 0.05
_MIN_ESTIMATE_CORRECTION = 0.2
_MAX_ESTIMATE_CORRECTION = 5.0


def _with_outcome(status: str, outcome: str | None) -> str:
    return f"{status} · {outcome}" if outcome else status


def _estimated_seconds(item: QueueItem) -> float:
    return (item.estimate.seconds or 0.0) if item.estimate else 0.0


def _progress_weight(item: QueueItem) -> float:
    if item.media_info and item.media_info.duration:
        return item.media_info.duration
    return max(item.source_size / 1_000_000, 1.0)


class QueueController(QObject):
    running_changed = Signal(bool)
    overall_progress = Signal(float, str)
    log_message = Signal(str)
    queue_finished = Signal(int, int)

    def __init__(self, model: QueueModel) -> None:
        super().__init__()
        self._model = model
        self._job_thread_pool = QThreadPool(self)
        self._job_thread_pool.setMaxThreadCount(1)
        self._context: JobContext | None = None
        self._encode_settings = EncodeSettings()
        self._output_settings = OutputSettings()
        self._running_task: JobTask | None = None
        self._current_item: QueueItem | None = None
        self._processed_items: list[QueueItem] = []
        self._stop_requested = False
        self._started_at = 0.0
        self._item_started_at = 0.0
        self._timed_items: list[tuple[float, float]] = []  # (estimated, actual) seconds

    @property
    def is_running(self) -> bool:
        return self._current_item is not None

    def start(
        self,
        context: JobContext,
        encode_settings: EncodeSettings,
        output_settings: OutputSettings,
    ) -> None:
        if self.is_running:
            return
        self._context = context
        self._encode_settings = encode_settings
        self._output_settings = output_settings
        self._processed_items = []
        self._timed_items = []
        self._stop_requested = False
        self._started_at = time.monotonic()
        if self._start_next_item():
            self.running_changed.emit(True)

    def stop(self) -> None:
        self._stop_requested = True
        if self._running_task is not None:
            self._running_task.cancel_event.set()

    def wait_until_done(self) -> None:
        self._job_thread_pool.waitForDone()

    def _start_next_item(self) -> bool:
        item = None if self._stop_requested else self._model.next_ready_item()
        if item is None or item.media_info is None or self._context is None:
            return False
        request = JobRequest(
            media_info=item.media_info,
            encode_settings=self._encode_settings,
            output_settings=self._output_settings,
            source_root=item.source_root,
            selected_tracks=item.selected_tracks,
        )
        item.status = QueueItemStatus.PROCESSING
        item.progress = 0.0
        item.status_message = "Starting"
        self._model.refresh_item(item)
        self._current_item = item
        self._item_started_at = time.monotonic()
        self._running_task = JobTask(item.item_id, request, self._context)
        self._running_task.signals.progress.connect(self._on_job_progress)
        self._running_task.signals.finished.connect(self._on_job_finished)
        self.log_message.emit(f"▶ {item.source_path}")
        self._job_thread_pool.start(self._running_task)
        return True

    def _on_job_progress(self, item_id: int, fraction: float, message: str) -> None:
        item = self._current_item
        if item is None or item.item_id != item_id:
            return
        item.progress = fraction
        item.status_message = message
        self._model.refresh_item(item)
        self._emit_overall_progress()

    def _on_job_finished(self, item_id: int, result: JobResult) -> None:
        item = self._current_item
        if item is None or item.item_id != item_id:
            return
        self._apply_result(item, result)
        self._record_timing(item, result)
        self._model.refresh_item(item)
        self._processed_items.append(item)
        self._current_item = None
        self._running_task = None
        if self._start_next_item():
            self._emit_overall_progress()
        else:
            self._finish_queue()

    def _apply_result(self, item: QueueItem, result: JobResult) -> None:
        for warning in result.warnings:
            self.log_message.emit(f"  ⚠ {warning}")
        if result.cancelled:
            item.status, item.status_message = QueueItemStatus.CANCELLED, "Cancelled"
            self.log_message.emit("  ✖ Cancelled")
            return
        if result.error:
            item.status, item.status_message = QueueItemStatus.FAILED, result.error
            self.log_message.emit(f"  ✖ {result.error}")
            if result.ffmpeg_error_output and result.ffmpeg_error_output != result.error:
                self.log_message.emit(result.ffmpeg_error_output)
            return
        if result.skipped_reason:
            item.status, item.progress = QueueItemStatus.SKIPPED, 1.0
            item.status_message = _with_outcome(result.skipped_reason, result.outcome)
            self.log_message.emit(f"  ↷ {item.status_message}")
            return
        item.status = QueueItemStatus.DONE
        item.progress = 1.0
        item.output_paths = result.output_paths
        item.output_size = result.output_size
        if result.source_deleted:
            status = "Done · source deleted"
        elif result.source_kept_reason:
            status = f"Done · source kept: {result.source_kept_reason}"
        else:
            status = "Done"
        item.status_message = _with_outcome(status, result.outcome)
        for path in result.output_paths:
            self.log_message.emit(f"  ✔ {path}")
        self.log_message.emit(
            f"  {format_size(item.source_size)} → {format_size(item.output_size)}"
        )

    def _record_timing(self, item: QueueItem, result: JobResult) -> None:
        measurement = result.encode_measurement
        if measurement is not None and self._context is not None:
            self._context.encode_speeds.record(
                measurement.video, measurement.pixels, measurement.seconds
            )
        if item.status is QueueItemStatus.DONE and _estimated_seconds(item):
            actual_seconds = time.monotonic() - self._item_started_at
            self._timed_items.append((_estimated_seconds(item), actual_seconds))

    def _estimate_correction(self) -> float:
        """How much longer than estimated this run's files have taken."""
        estimated = sum(estimate for estimate, _actual in self._timed_items)
        if not estimated:
            return 1.0
        actual = sum(actual for _estimate, actual in self._timed_items)
        return min(_MAX_ESTIMATE_CORRECTION, max(_MIN_ESTIMATE_CORRECTION, actual / estimated))

    def _remaining_seconds(self, pending_items: list[QueueItem]) -> float | None:
        correction = self._estimate_correction()
        remaining = sum(_estimated_seconds(item) for item in pending_items) * correction
        item = self._current_item
        if item is not None:
            elapsed = time.monotonic() - self._item_started_at
            if item.progress >= _MIN_PROGRESS_TO_EXTRAPOLATE:
                remaining += elapsed / item.progress - elapsed
            else:
                remaining += max(0.0, _estimated_seconds(item) * correction - elapsed)
        return remaining or None

    def _emit_overall_progress(self) -> None:
        pending_items = [item for item in self._model.items if item.status is QueueItemStatus.READY]
        current_items = [self._current_item] if self._current_item else []
        all_items = [*self._processed_items, *current_items, *pending_items]
        total_weight = sum(_progress_weight(item) for item in all_items)
        done_weight = sum(_progress_weight(item) for item in self._processed_items)
        if self._current_item:
            done_weight += _progress_weight(self._current_item) * self._current_item.progress
        fraction = done_weight / total_weight if total_weight else 0.0
        position = len(self._processed_items) + 1
        text = f"File {position} of {position + len(pending_items)}"
        if self._current_item:
            text += f" · {self._current_item.source_path.name}"
        if remaining_seconds := self._remaining_seconds(pending_items):
            text += f" · about {format_duration(remaining_seconds)} left"
        self.overall_progress.emit(fraction, text)

    def _count_processed(self, status: QueueItemStatus) -> int:
        return sum(1 for item in self._processed_items if item.status is status)

    def _finish_queue(self) -> None:
        done_count = self._count_processed(QueueItemStatus.DONE)
        skipped_count = self._count_processed(QueueItemStatus.SKIPPED)
        failed_count = self._count_processed(QueueItemStatus.FAILED)
        elapsed = format_duration(time.monotonic() - self._started_at)
        skipped_note = f", {skipped_count} skipped" if skipped_count else ""
        self.log_message.emit(
            f"Queue finished in {elapsed}: {done_count} done{skipped_note}, {failed_count} failed"
        )
        self.overall_progress.emit(0.0 if self._stop_requested else 1.0, "")
        self.running_changed.emit(False)
        self.queue_finished.emit(done_count, failed_count)
