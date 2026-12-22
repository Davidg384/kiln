"""Main application window: wires the panels, the queue and background work together."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QRunnable, Qt, QThreadPool, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from kiln import APP_NAME, __version__
from kiln.conversion.dash import MANIFEST_FILE_NAME
from kiln.conversion.time_estimate import EncodeSpeeds
from kiln.ffmpeg.executables import FFmpegTools, find_tools_in_directory, locate_ffmpeg
from kiln.ffmpeg.gpu import GpuInfo
from kiln.ffmpeg.probe import MediaInfo
from kiln.files.output_paths import output_directory
from kiln.files.video_scanner import VIDEO_EXTENSIONS, find_video_files, is_video_file
from kiln.gui.background_tasks import EncoderDetectionTask, OcrDetectionTask, ProbeTask
from kiln.gui.file_manager import reveal_in_file_manager
from kiln.gui.queue.controller import QueueController
from kiln.gui.queue.model import QueueModel
from kiln.gui.widgets.library_panel import LibraryPanel
from kiln.gui.widgets.queue_panel import QueuePanel
from kiln.gui.widgets.settings_panel import SettingsPanel
from kiln.gui.widgets.track_selection_dialog import TrackSelectionDialog
from kiln.jobs.job import JobContext, JobEstimate, JobRequest, estimate_job
from kiln.jobs.queue_item import QueueItem, QueueItemStatus
from kiln.ocr.tools import SECONV_NAME, OcrTools
from kiln.settings import AppSettings, save_settings

_PROBE_THREAD_COUNT = 4
_SETTINGS_DEBOUNCE_MS = 200
_LOG_MAX_LINES = 5000
_PROGRESS_BAR_STEPS = 1000
_FFMPEG_HELP = (
    "FFmpeg was not found. Install it, for example with\n\n"
    "    winget install Gyan.FFmpeg\n\n"
    "and restart the app, or choose the folder that contains ffmpeg.exe and ffprobe.exe."
)
_OCR_MISSING = (
    "OCR: seconv and Tesseract not found, so image subtitles (PGS, VobSub) are left out "
    "of outputs that can only hold text subtitles"
)


def _valid_pixel_rates(saved: dict[str, object]) -> dict[str, float]:
    return {
        key: float(rate)
        for key, rate in saved.items()
        if isinstance(rate, int | float) and not isinstance(rate, bool) and rate > 0
    }


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1680, 980)
        self.setAcceptDrops(True)
        self._settings = settings
        self._ffmpeg_tools: FFmpegTools | None = locate_ffmpeg(settings.ffmpeg_dir)
        self._gpu_info = GpuInfo()
        self._compiled_encoders: frozenset[str] = frozenset()
        self._ocr_tools: OcrTools | None = None
        self._encode_speeds = EncodeSpeeds(_valid_pixel_rates(settings.encode_speeds))
        self._probe_thread_pool = QThreadPool(self)
        self._probe_thread_pool.setMaxThreadCount(_PROBE_THREAD_COUNT)
        self._background_thread_pool = QThreadPool(self)
        self._running_tasks: set[QRunnable] = set()

        self.queue_model = QueueModel()
        self.queue_controller = QueueController(self.queue_model)
        self.library_panel = LibraryPanel(settings.include_subfolders)
        self.queue_panel = QueuePanel(self.queue_model)
        self.settings_panel = SettingsPanel(settings)

        self._settings_debounce_timer = QTimer(self)
        self._settings_debounce_timer.setSingleShot(True)
        self._settings_debounce_timer.setInterval(_SETTINGS_DEBOUNCE_MS)

        self._build_menu()
        self._build_layout()
        self._connect_signals()
        self._detect_encoders_and_gpu()
        self._detect_ocr_tools()
        if settings.last_directory and Path(settings.last_directory).is_dir():
            self.library_panel.open_folder(Path(settings.last_directory))
        if self._ffmpeg_tools is None:
            QTimer.singleShot(0, self._prompt_for_ffmpeg)

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        self._add_menu_action(
            file_menu, "Add Files…", self._choose_files, QKeySequence.StandardKey.Open
        )
        self._add_menu_action(file_menu, "Open Folder…", self._choose_folder, "Ctrl+Shift+O")
        file_menu.addSeparator()
        self._add_menu_action(file_menu, "Quit", self.close, QKeySequence.StandardKey.Quit)
        tools_menu = self.menuBar().addMenu("&Tools")
        self._add_menu_action(tools_menu, "Locate FFmpeg…", self._choose_ffmpeg_folder)
        self._add_menu_action(tools_menu, "Locate seconv (OCR)…", self._choose_seconv_folder)
        self._add_menu_action(tools_menu, "Detect GPU Again", self._detect_encoders_and_gpu)
        help_menu = self.menuBar().addMenu("&Help")
        self._add_menu_action(help_menu, "About", self._show_about)

    def _add_menu_action(
        self,
        menu: QMenu,
        text: str,
        handler: Callable[[], object],
        shortcut: QKeySequence.StandardKey | str | None = None,
    ) -> None:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(shortcut)
        action.triggered.connect(handler)
        menu.addAction(action)

    def _build_layout(self) -> None:
        central_widget = QWidget()
        root_layout = QVBoxLayout(central_widget)
        root_layout.setContentsMargins(16, 12, 16, 14)
        root_layout.setSpacing(12)
        root_layout.addLayout(self._build_header())

        centre_splitter = QSplitter(Qt.Orientation.Vertical)
        centre_splitter.addWidget(self.queue_panel)
        centre_splitter.addWidget(self._build_log_panel())
        centre_splitter.setStretchFactor(0, 4)
        centre_splitter.setStretchFactor(1, 1)
        centre_splitter.setSizes([700, 160])

        column_splitter = QSplitter(Qt.Orientation.Horizontal)
        column_splitter.setHandleWidth(10)
        column_splitter.addWidget(self.library_panel)
        column_splitter.addWidget(centre_splitter)
        column_splitter.addWidget(self.settings_panel)
        column_splitter.setStretchFactor(1, 1)
        column_splitter.setSizes([290, 1000, 370])
        root_layout.addWidget(column_splitter, 1)
        root_layout.addLayout(self._build_footer())

        self.setCentralWidget(central_widget)
        self._update_ffmpeg_badge()

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 18pt; font-weight: 700;")
        subtitle = QLabel("Convert, compress and split videos with FFmpeg")
        subtitle.setObjectName("Muted")
        header.addWidget(title)
        header.addSpacing(10)
        header.addWidget(subtitle, 0, Qt.AlignmentFlag.AlignBottom)
        header.addStretch()
        self.ffmpeg_badge = QLabel()
        self.ffmpeg_badge.setObjectName("Badge")
        self.gpu_badge = QLabel("GPU: detecting…")
        self.gpu_badge.setObjectName("Badge")
        header.addWidget(self.ffmpeg_badge)
        header.addWidget(self.gpu_badge)
        return header

    def _build_log_panel(self) -> QWidget:
        log_panel = QWidget()
        log_panel.setObjectName("Panel")
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(14, 10, 14, 12)
        log_title = QLabel("Log")
        log_title.setObjectName("CardTitle")
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(_LOG_MAX_LINES)
        self.log_view.setStyleSheet("font-family: Consolas, monospace; font-size: 9pt;")
        log_layout.addWidget(log_title)
        log_layout.addWidget(self.log_view)
        return log_panel

    def _build_footer(self) -> QHBoxLayout:
        footer = QHBoxLayout()
        footer.setSpacing(12)
        progress_column = QVBoxLayout()
        progress_column.setSpacing(4)
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("Muted")
        self.overall_progress_bar = QProgressBar()
        self.overall_progress_bar.setRange(0, _PROGRESS_BAR_STEPS)
        self.overall_progress_bar.setTextVisible(False)
        progress_column.addWidget(self.status_label)
        progress_column.addWidget(self.overall_progress_bar)
        footer.addLayout(progress_column, 1)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("Danger")
        self.stop_button.setEnabled(False)
        self.start_button = QPushButton("Start Queue")
        self.start_button.setObjectName("Primary")
        self.start_button.setMinimumWidth(170)
        footer.addWidget(self.stop_button)
        footer.addWidget(self.start_button)
        return footer

    def _connect_signals(self) -> None:
        self.library_panel.open_folder_requested.connect(self._choose_folder)
        self.library_panel.add_files_requested.connect(self._choose_files)
        self.library_panel.include_subfolders_changed.connect(self._on_include_subfolders_changed)
        self.library_panel.add_paths_requested.connect(self._add_paths)
        self.queue_panel.track_selection_requested.connect(self._edit_track_selection)
        self.queue_panel.open_folder_requested.connect(self._open_destination_folder)
        self.settings_panel.changed.connect(self._settings_debounce_timer.start)
        self._settings_debounce_timer.timeout.connect(self._on_settings_changed)
        self.queue_model.rowsRemoved.connect(self._mark_queued_files_in_library)
        self.start_button.clicked.connect(self._start_queue)
        self.stop_button.clicked.connect(self.queue_controller.stop)
        self.queue_controller.running_changed.connect(self._on_running_changed)
        self.queue_controller.overall_progress.connect(self._on_overall_progress)
        self.queue_controller.log_message.connect(self.log_view.appendPlainText)
        self.queue_controller.queue_finished.connect(self._on_queue_finished)

    def _update_ffmpeg_badge(self) -> None:
        ffmpeg_found = self._ffmpeg_tools is not None
        self.ffmpeg_badge.setText("FFmpeg ready" if ffmpeg_found else "FFmpeg missing")
        self.ffmpeg_badge.setProperty("active", ffmpeg_found)
        self.ffmpeg_badge.style().polish(self.ffmpeg_badge)

    def _detect_encoders_and_gpu(self) -> None:
        self.gpu_badge.setText("GPU: detecting…")
        task = EncoderDetectionTask(self._ffmpeg_tools)
        task.signals.finished.connect(self._on_encoders_and_gpu_detected)
        self._run_in_background(task, self._background_thread_pool)

    def _on_encoders_and_gpu_detected(
        self, gpu_info: GpuInfo, compiled_encoders: frozenset[str]
    ) -> None:
        self._gpu_info, self._compiled_encoders = gpu_info, compiled_encoders
        self.gpu_badge.setText(
            f"GPU: {gpu_info.summary()}" if gpu_info.name else "GPU: none · CPU encoding"
        )
        self.gpu_badge.setProperty("active", gpu_info.can_encode)
        self.gpu_badge.style().polish(self.gpu_badge)
        self.log_view.appendPlainText(f"GPU: {gpu_info.summary()}")
        self.settings_panel.set_detected_encoders(gpu_info, compiled_encoders)

    def _detect_ocr_tools(self) -> None:
        task = OcrDetectionTask(self._settings.seconv_dir)
        task.signals.finished.connect(self._on_ocr_tools_detected)
        self._run_in_background(task, self._background_thread_pool)

    def _on_ocr_tools_detected(self, ocr_tools: OcrTools | None) -> None:
        self._ocr_tools = ocr_tools
        self.log_view.appendPlainText(f"OCR: {ocr_tools.summary()}" if ocr_tools else _OCR_MISSING)
        self.queue_model.update_estimates(self._estimate_item)

    def _choose_seconv_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, f"Folder containing {SECONV_NAME}")
        if not folder:
            return
        if not (Path(folder) / SECONV_NAME).is_file():
            QMessageBox.warning(self, APP_NAME, f"That folder has no {SECONV_NAME}.")
            return
        self._settings.seconv_dir = folder
        self._save_settings()
        self._detect_ocr_tools()

    def _prompt_for_ffmpeg(self) -> None:
        message_box = QMessageBox(
            QMessageBox.Icon.Warning, "FFmpeg not found", _FFMPEG_HELP, parent=self
        )
        locate_button = message_box.addButton("Locate…", QMessageBox.ButtonRole.AcceptRole)
        message_box.addButton(QMessageBox.StandardButton.Close)
        message_box.exec()
        if message_box.clickedButton() is locate_button:
            self._choose_ffmpeg_folder()

    def _choose_ffmpeg_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder containing ffmpeg.exe")
        if not folder:
            return
        tools = find_tools_in_directory(Path(folder))
        if tools is None:
            QMessageBox.warning(self, APP_NAME, "That folder has no ffmpeg and ffprobe programs.")
            return
        self._ffmpeg_tools = tools
        self._settings.ffmpeg_dir = folder
        self._save_settings()
        self._update_ffmpeg_badge()
        self._detect_encoders_and_gpu()

    def _run_in_background(self, task: QRunnable, thread_pool: QThreadPool) -> None:
        """Keep a Python reference to the task so it isn't garbage-collected before it reports."""
        self._running_tasks.add(task)
        task.signals.finished.connect(lambda *_: self._running_tasks.discard(task))
        thread_pool.start(task)

    def _job_context(self) -> JobContext:
        tools = self._ffmpeg_tools or FFmpegTools("ffmpeg", "ffprobe")
        return JobContext(
            tools,
            self._gpu_info.working_encoders,
            self._compiled_encoders or None,
            self._ocr_tools,
            self._encode_speeds,
        )

    def _choose_files(self) -> None:
        patterns = " ".join(f"*{extension}" for extension in sorted(VIDEO_EXTENSIONS))
        file_names, _ = QFileDialog.getOpenFileNames(
            self,
            "Add videos",
            self._settings.last_directory,
            f"Videos ({patterns});;All files (*)",
        )
        if file_names:
            self._add_paths([Path(file_name) for file_name in file_names], None)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Open folder", self._settings.last_directory
        )
        if folder:
            self._settings.last_directory = folder
            self._save_settings()
            self.library_panel.open_folder(Path(folder))

    def _on_include_subfolders_changed(self, checked: bool) -> None:
        self._settings.include_subfolders = checked
        self._save_settings()

    def _add_paths(self, paths: list[Path], source_root: Path | None) -> None:
        if self._ffmpeg_tools is None:
            self._prompt_for_ffmpeg()
            return
        added_items = self.queue_model.add_files((path, source_root) for path in paths)
        for item in added_items:
            task = ProbeTask(self._ffmpeg_tools.ffprobe_path, item.item_id, item.source_path)
            task.signals.finished.connect(self._on_file_probed)
            self._run_in_background(task, self._probe_thread_pool)
        skipped_count = len(paths) - len(added_items)
        skipped_note = f" ({skipped_count} already queued)" if skipped_count else ""
        self.status_label.setText(f"Added {len(added_items)} file(s) to the queue{skipped_note}")
        self._mark_queued_files_in_library()

    def _on_file_probed(self, item_id: int, media_info: MediaInfo | None, error: str) -> None:
        item = self.queue_model.find_item(item_id)
        if item is None:
            return
        if media_info is None:
            item.status = QueueItemStatus.UNREADABLE
            item.status_message = error
            self.log_view.appendPlainText(f"✖ Could not read {item.source_path}: {error}")
        else:
            item.media_info = media_info
            item.status = QueueItemStatus.READY
            item.estimate = self._estimate_item(item)
        self.queue_model.refresh_item(item)

    def _mark_queued_files_in_library(self, *_: object) -> None:
        self.library_panel.mark_queued_paths({item.source_path for item in self.queue_model.items})

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        recursive = self.library_panel.include_subfolders.isChecked()
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_dir():
                self._add_paths(find_video_files(path, recursive), path)
            elif path.is_file() and is_video_file(path):
                self._add_paths([path], None)

    def _estimate_item(self, item: QueueItem) -> JobEstimate | None:
        if item.media_info is None:
            return None
        request = JobRequest(
            media_info=item.media_info,
            encode_settings=self.settings_panel.encode_settings(),
            output_settings=self.settings_panel.output_settings(),
            source_root=item.source_root,
            selected_tracks=item.selected_tracks,
        )
        return estimate_job(request, self._job_context())

    def _on_settings_changed(self) -> None:
        self.queue_model.update_estimates(self._estimate_item)
        self._save_settings()

    def _save_settings(self) -> None:
        self._settings.encode_speeds = dict(self._encode_speeds.pixel_rates)
        self._settings.encode = self.settings_panel.encode_settings()
        self._settings.output = self.settings_panel.output_settings()
        try:
            save_settings(self._settings)
        except OSError as exc:
            self.log_view.appendPlainText(f"Could not save settings: {exc}")

    def _edit_track_selection(self, item_id: int) -> None:
        item = self.queue_model.find_item(item_id)
        if item is None or item.media_info is None or not item.is_mkv:
            return
        output_settings = self.settings_panel.output_settings()
        dialog = TrackSelectionDialog(
            item.media_info, item.selected_tracks, output_settings.extract_subtitles, self
        )
        if not dialog.exec():
            return
        item.selected_tracks = dialog.selected_stream_indexes()
        item.estimate = self._estimate_item(item)
        self.queue_model.refresh_item(item)
        if not output_settings.extract_mkv_tracks:
            self.status_label.setText(
                "Track choice saved. Turn on MKV track extraction in the settings to use it."
            )

    def _start_queue(self) -> None:
        if self._ffmpeg_tools is None:
            self._prompt_for_ffmpeg()
            return
        if self.queue_model.next_ready_item() is None:
            self.status_label.setText("Nothing queued. Add videos first.")
            return
        output_settings = self.settings_panel.output_settings()
        if self.settings_panel.uses_custom_output_folder() and not output_settings.output_dir:
            QMessageBox.warning(self, APP_NAME, "Choose an output folder first.")
            return
        if output_settings.delete_source and not self._confirm_source_deletion(
            output_settings.use_recycle_bin
        ):
            return
        self._save_settings()
        self.queue_controller.start(
            self._job_context(), self.settings_panel.encode_settings(), output_settings
        )

    def _confirm_source_deletion(self, use_recycle_bin: bool) -> bool:
        destination = "moved to the Recycle Bin" if use_recycle_bin else "permanently deleted"
        answer = QMessageBox.question(
            self,
            "Delete source files?",
            f"Each source video will be {destination} after it is processed successfully. "
            "Continue?",
        )
        return answer == QMessageBox.StandardButton.Yes

    def _on_running_changed(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.start_button.setText("Processing…" if running else "Start Queue")
        self.stop_button.setEnabled(running)
        self.settings_panel.set_locked(running)
        if running:
            self.overall_progress_bar.setValue(0)

    def _on_overall_progress(self, fraction: float, status_text: str) -> None:
        self.overall_progress_bar.setValue(round(fraction * _PROGRESS_BAR_STEPS))
        if status_text:
            self.status_label.setText(status_text)

    def _open_destination_folder(self, item_id: int) -> None:
        item = self.queue_model.find_item(item_id)
        if item is None:
            return
        if item.output_paths and item.output_paths[0].exists():
            output = item.output_paths[0]
            reveal_in_file_manager(output.parent if output.name == MANIFEST_FILE_NAME else output)
            return
        settings = self.settings_panel.output_settings()
        folder = output_directory(item.source_path, item.source_root, settings)
        if folder.is_dir():
            reveal_in_file_manager(folder, select=False)
        else:
            self.status_label.setText(f"{folder} doesn't exist yet: nothing was written there.")

    def _on_queue_finished(self, done_count: int, failed_count: int) -> None:
        self._save_settings()
        summary = f"Finished: {done_count} done"
        if failed_count:
            summary += f", {failed_count} failed (see the log)"
        self.status_label.setText(summary)
        self.queue_model.update_estimates(self._estimate_item)
        self._mark_queued_files_in_library()
        if self.library_panel.root:
            self.library_panel.rescan()
            self._mark_queued_files_in_library()

    def _show_about(self) -> None:
        ffmpeg_location = self._ffmpeg_tools.ffmpeg_path if self._ffmpeg_tools else "not found"
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br>Batch video conversion built on FFmpeg.<br>"
            f"FFmpeg: {ffmpeg_location}",
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.queue_controller.is_running:
            answer = QMessageBox.question(
                self, APP_NAME, "A file is still being processed. Stop and quit?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.queue_controller.stop()
            self.queue_controller.wait_until_done()
        self._save_settings()
        event.accept()
