"""Main application window: wires the panels, the queue and background work together."""

from pathlib import Path

from PySide6.QtCore import QRunnable, Qt, QThreadPool, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from kiln import APP_NAME, __version__
from kiln.core.ffmpeg_tools import FFmpegTools, locate_ffmpeg, tools_in_directory
from kiln.core.gpu import GpuInfo
from kiln.core.job import Estimate, JobContext, JobRequest, estimate_job
from kiln.core.media_info import MediaInfo
from kiln.core.queue_item import ItemStatus, QueueItem
from kiln.core.scanner import VIDEO_EXTENSIONS, is_video_file, scan_directory
from kiln.core.settings import AppSettings, save_settings
from kiln.gui.library_panel import LibraryPanel
from kiln.gui.queue_controller import QueueController
from kiln.gui.queue_model import QueueModel
from kiln.gui.queue_panel import QueuePanel
from kiln.gui.settings_panel import SettingsPanel
from kiln.gui.track_dialog import TrackDialog
from kiln.gui.workers import EnvironmentTask, ProbeTask

_PROBE_THREADS = 4
_SETTINGS_DEBOUNCE_MS = 200
_LOG_MAX_LINES = 5000
_FFMPEG_HELP = (
    "FFmpeg was not found. Install it, for example with\n\n"
    "    winget install Gyan.FFmpeg\n\n"
    "and restart the app, or choose the folder that contains ffmpeg.exe and ffprobe.exe."
)


class MainWindow(QMainWindow):
    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1680, 980)
        self.setAcceptDrops(True)
        self._settings = settings
        self._tools: FFmpegTools | None = locate_ffmpeg(settings.ffmpeg_dir)
        self._gpu = GpuInfo()
        self._encoders: frozenset[str] = frozenset()
        self._probe_pool = QThreadPool(self)
        self._probe_pool.setMaxThreadCount(_PROBE_THREADS)
        self._background_pool = QThreadPool(self)
        self._pending_tasks: set[QRunnable] = set()

        self.model = QueueModel()
        self.controller = QueueController(self.model)
        self.library = LibraryPanel(settings.include_subfolders)
        self.queue = QueuePanel(self.model)
        self.settings_panel = SettingsPanel(settings)

        self._settings_timer = QTimer(self)
        self._settings_timer.setSingleShot(True)
        self._settings_timer.setInterval(_SETTINGS_DEBOUNCE_MS)

        self._build_menu()
        self._build_layout()
        self._connect_signals()
        self._detect_environment()
        if settings.last_directory and Path(settings.last_directory).is_dir():
            self.library.open(Path(settings.last_directory))
        if self._tools is None:
            QTimer.singleShot(0, self._prompt_for_ffmpeg)

    # Construction

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        self._add_action(file_menu, "Add Files…", self._choose_files, QKeySequence.StandardKey.Open)
        self._add_action(file_menu, "Open Folder…", self._choose_folder, "Ctrl+Shift+O")
        file_menu.addSeparator()
        self._add_action(file_menu, "Quit", self.close, QKeySequence.StandardKey.Quit)
        tools_menu = self.menuBar().addMenu("&Tools")
        self._add_action(tools_menu, "Locate FFmpeg…", self._locate_ffmpeg)
        self._add_action(tools_menu, "Detect GPU Again", self._detect_environment)
        help_menu = self.menuBar().addMenu("&Help")
        self._add_action(help_menu, "About", self._show_about)

    def _add_action(self, menu, text: str, handler, shortcut=None) -> None:
        action = QAction(text, self)
        if shortcut is not None:
            action.setShortcut(shortcut)
        action.triggered.connect(handler)
        menu.addAction(action)

    def _build_layout(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 14)
        root.setSpacing(12)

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
        root.addLayout(header)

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

        centre = QSplitter(Qt.Orientation.Vertical)
        centre.addWidget(self.queue)
        centre.addWidget(log_panel)
        centre.setStretchFactor(0, 4)
        centre.setStretchFactor(1, 1)
        centre.setSizes([700, 160])

        columns = QSplitter(Qt.Orientation.Horizontal)
        columns.setHandleWidth(10)
        columns.addWidget(self.library)
        columns.addWidget(centre)
        columns.addWidget(self.settings_panel)
        columns.setStretchFactor(1, 1)
        columns.setSizes([290, 1000, 370])
        root.addWidget(columns, 1)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        progress_box = QVBoxLayout()
        progress_box.setSpacing(4)
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("Muted")
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setTextVisible(False)
        progress_box.addWidget(self.status_label)
        progress_box.addWidget(self.progress)
        footer.addLayout(progress_box, 1)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setObjectName("Danger")
        self.stop_button.setEnabled(False)
        self.start_button = QPushButton("Start Queue")
        self.start_button.setObjectName("Primary")
        self.start_button.setMinimumWidth(170)
        footer.addWidget(self.stop_button)
        footer.addWidget(self.start_button)
        root.addLayout(footer)

        self.setCentralWidget(central)
        self._update_ffmpeg_badge()

    def _connect_signals(self) -> None:
        self.library.open_folder_requested.connect(self._choose_folder)
        self.library.add_files_requested.connect(self._choose_files)
        self.library.include_subfolders_changed.connect(self._on_include_subfolders)
        self.library.add_requested.connect(self._add_paths)
        self.queue.tracks_requested.connect(self._edit_tracks)
        self.settings_panel.changed.connect(self._settings_timer.start)
        self._settings_timer.timeout.connect(self._on_settings_changed)
        self.model.rowsRemoved.connect(self._mark_library)
        self.start_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self.controller.stop)
        self.controller.running_changed.connect(self._on_running_changed)
        self.controller.overall_progress.connect(self._on_overall_progress)
        self.controller.log.connect(self.log_view.appendPlainText)
        self.controller.finished.connect(self._on_queue_finished)

    # Environment

    def _update_ffmpeg_badge(self) -> None:
        found = self._tools is not None
        self.ffmpeg_badge.setText("FFmpeg ready" if found else "FFmpeg missing")
        self.ffmpeg_badge.setProperty("active", found)
        self.ffmpeg_badge.style().polish(self.ffmpeg_badge)

    def _detect_environment(self) -> None:
        self.gpu_badge.setText("GPU: detecting…")
        task = EnvironmentTask(self._tools)
        task.signals.finished.connect(self._on_environment)
        self._run_background(task, self._background_pool)

    def _on_environment(self, gpu: GpuInfo, encoders: frozenset[str]) -> None:
        self._gpu, self._encoders = gpu, encoders
        self.gpu_badge.setText(f"GPU: {gpu.summary()}" if gpu.name else "GPU: none · CPU encoding")
        self.gpu_badge.setProperty("active", gpu.available)
        self.gpu_badge.style().polish(self.gpu_badge)
        self.log_view.appendPlainText(f"GPU: {gpu.summary()}")
        self.settings_panel.set_environment(gpu, encoders)

    def _prompt_for_ffmpeg(self) -> None:
        box = QMessageBox(QMessageBox.Icon.Warning, "FFmpeg not found", _FFMPEG_HELP, parent=self)
        locate = box.addButton("Locate…", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is locate:
            self._locate_ffmpeg()

    def _locate_ffmpeg(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Folder containing ffmpeg.exe")
        if not folder:
            return
        tools = tools_in_directory(Path(folder))
        if tools is None:
            QMessageBox.warning(self, APP_NAME, "That folder has no ffmpeg and ffprobe programs.")
            return
        self._tools = tools
        self._settings.ffmpeg_dir = folder
        self._save_settings()
        self._update_ffmpeg_badge()
        self._detect_environment()

    def _run_background(self, task: QRunnable, pool: QThreadPool) -> None:
        """Keep the Python wrapper alive until the task reports back."""
        self._pending_tasks.add(task)
        task.signals.finished.connect(lambda *_: self._pending_tasks.discard(task))
        pool.start(task)

    def _context(self) -> JobContext:
        tools = self._tools or FFmpegTools("ffmpeg", "ffprobe")
        return JobContext(tools, self._gpu.encoders, self._encoders or None)

    # Adding files

    def _choose_files(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))
        files, _ = QFileDialog.getOpenFileNames(
            self, "Add videos", self._settings.last_directory, f"Videos ({patterns});;All files (*)"
        )
        if files:
            self._add_paths([Path(f) for f in files], None)

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Open folder", self._settings.last_directory
        )
        if folder:
            self._settings.last_directory = folder
            self._save_settings()
            self.library.open(Path(folder))

    def _on_include_subfolders(self, checked: bool) -> None:
        self._settings.include_subfolders = checked
        self._save_settings()

    def _add_paths(self, paths: list[Path], root: Path | None) -> None:
        if self._tools is None:
            self._prompt_for_ffmpeg()
            return
        items = self.model.add((path, root) for path in paths)
        for item in items:
            task = ProbeTask(self._tools.ffprobe, item.id, item.source)
            task.signals.finished.connect(self._on_probed)
            self._run_background(task, self._probe_pool)
        skipped = len(paths) - len(items)
        note = f" ({skipped} already queued)" if skipped else ""
        self.status_label.setText(f"Added {len(items)} file(s) to the queue{note}")
        self._mark_library()

    def _on_probed(self, item_id: int, info: MediaInfo | None, error: str) -> None:
        item = self.model.find(item_id)
        if item is None:
            return
        if info is None:
            item.status = ItemStatus.UNREADABLE
            item.message = error
            self.log_view.appendPlainText(f"✖ Could not read {item.source}: {error}")
        else:
            item.info = info
            item.status = ItemStatus.READY
            item.estimate = self._estimate(item)
        self.model.refresh(item)

    def _mark_library(self, *_: object) -> None:
        self.library.mark_queued({item.source for item in self.model.items})

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        recursive = self.library.include_subfolders.isChecked()
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_dir():
                self._add_paths(scan_directory(path, recursive), path)
            elif path.is_file() and is_video_file(path):
                self._add_paths([path], None)

    # Settings and estimates

    def _estimate(self, item: QueueItem) -> Estimate | None:
        if item.info is None:
            return None
        request = JobRequest(
            info=item.info,
            encode=self.settings_panel.encode_settings(),
            output=self.settings_panel.output_settings(),
            source_root=item.source_root,
            selected_tracks=item.selected_tracks,
        )
        return estimate_job(request, self._context())

    def _on_settings_changed(self) -> None:
        self.model.update_estimates(self._estimate)
        self._save_settings()

    def _save_settings(self) -> None:
        self._settings.encode = self.settings_panel.encode_settings()
        self._settings.output = self.settings_panel.output_settings()
        try:
            save_settings(self._settings)
        except OSError as exc:
            self.log_view.appendPlainText(f"Could not save settings: {exc}")

    def _edit_tracks(self, item_id: int) -> None:
        item = self.model.find(item_id)
        if item is None or item.info is None or not item.is_mkv:
            return
        output = self.settings_panel.output_settings()
        dialog = TrackDialog(item.info, item.selected_tracks, output.extract_subtitles, self)
        if not dialog.exec():
            return
        item.selected_tracks = dialog.selection()
        item.estimate = self._estimate(item)
        self.model.refresh(item)
        if not output.extract_mkv_tracks:
            self.status_label.setText(
                "Track choice saved. Turn on MKV track extraction in the settings to use it."
            )

    # Processing

    def _start(self) -> None:
        if self._tools is None:
            self._prompt_for_ffmpeg()
            return
        if self.model.next_ready() is None:
            self.status_label.setText("Nothing queued. Add videos first.")
            return
        output = self.settings_panel.output_settings()
        if self.settings_panel.output_custom.isChecked() and not output.output_dir:
            QMessageBox.warning(self, APP_NAME, "Choose an output folder first.")
            return
        if output.delete_source and not self._confirm_deletion(output.use_recycle_bin):
            return
        self._save_settings()
        self.controller.start(self._context(), self.settings_panel.encode_settings(), output)

    def _confirm_deletion(self, recycle: bool) -> bool:
        where = "moved to the Recycle Bin" if recycle else "permanently deleted"
        answer = QMessageBox.question(
            self,
            "Delete source files?",
            f"Each source video will be {where} after it is processed successfully. Continue?",
        )
        return answer == QMessageBox.StandardButton.Yes

    def _on_running_changed(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.start_button.setText("Processing…" if running else "Start Queue")
        self.stop_button.setEnabled(running)
        self.settings_panel.set_locked(running)
        if running:
            self.progress.setValue(0)

    def _on_overall_progress(self, fraction: float, text: str) -> None:
        self.progress.setValue(round(fraction * 1000))
        if text:
            self.status_label.setText(text)

    def _on_queue_finished(self, done: int, failed: int) -> None:
        summary = f"Finished: {done} done"
        if failed:
            summary += f", {failed} failed (see the log)"
        self.status_label.setText(summary)
        self.model.update_estimates(self._estimate)
        self._mark_library()
        if self.library.root:
            self.library.rescan()
            self._mark_library()

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br>Batch video conversion built on FFmpeg.<br>"
            f"FFmpeg: {self._tools.ffmpeg if self._tools else 'not found'}",
        )

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.controller.is_running:
            answer = QMessageBox.question(
                self, APP_NAME, "A file is still being processed. Stop and quit?"
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.controller.stop()
            self.controller.wait()
        self._save_settings()
        event.accept()
