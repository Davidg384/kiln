"""Headless smoke tests: the real window and dialog, without a display."""

import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from kiln import APP_NAME
from kiln.ffmpeg.executables import FFmpegTools, locate_ffmpeg
from kiln.ffmpeg.probe import MediaInfo
from kiln.gui import main_window
from kiln.gui.main_window import MainWindow
from kiln.gui.widgets.track_selection_dialog import TrackSelectionDialog
from kiln.jobs.queue_item import QueueItemStatus
from kiln.settings import AppSettings, EncodeSettings, load_settings

INSTALLED_TOOLS = locate_ffmpeg()
_TIMEOUT_SECONDS = 60


def _wait_until(condition: Callable[[], bool], description: str) -> None:
    deadline = time.monotonic() + _TIMEOUT_SECONDS
    while not condition():
        assert time.monotonic() < deadline, f"Timed out waiting for {description}"
        QTest.qWait(10)


@pytest.fixture
def open_window(
    qt_application: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[FFmpegTools], MainWindow]]:
    """Opens windows whose settings file is in ``tmp_path`` instead of the user's own."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "config"))
    windows: list[MainWindow] = []

    def open_with(tools: FFmpegTools) -> MainWindow:
        monkeypatch.setattr(main_window, "locate_ffmpeg", lambda _: tools)
        settings = AppSettings(
            encode=EncodeSettings(container="mp4", video_codec="h264", speed=0, use_gpu=False)
        )
        window = MainWindow(settings)
        windows.append(window)
        window.show()
        _wait_until(lambda: "detecting" not in window.gpu_badge.text(), "encoder detection")
        return window

    yield open_with
    for window in windows:
        if window.queue_controller.is_running:
            window.queue_controller.stop()
            window.queue_controller.wait_until_done()
            _wait_until(lambda w=window: not w.queue_controller.is_running, "the queue to stop")
        window.close()


def test_main_window_opens_and_saves_settings_on_close(
    open_window: Callable[[FFmpegTools], MainWindow],
) -> None:
    window = open_window(FFmpegTools("missing-ffmpeg", "missing-ffprobe"))
    assert window.isVisible()
    assert window.windowTitle() == APP_NAME
    assert not window.grab().isNull()

    window.settings_panel.compression_slider.setValue(73)
    window.close()
    assert load_settings().encode.compression == 73


@pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed")
def test_queue_converts_an_added_file(
    open_window: Callable[[FFmpegTools], MainWindow], tmp_path: Path
) -> None:
    assert INSTALLED_TOOLS is not None
    source = tmp_path / "sample.mkv"
    subprocess.run(
        [
            INSTALLED_TOOLS.ffmpeg_path,
            *("-hide_banner", "-loglevel", "error"),
            *("-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=1"),
            *("-c:v", "libx264", str(source)),
        ],
        check=True,
    )
    window = open_window(INSTALLED_TOOLS)

    window.library_panel.add_paths_requested.emit([source], None)
    (item,) = window.queue_model.items
    _wait_until(lambda: item.status is not QueueItemStatus.PROBING, "ffprobe")
    assert item.status is QueueItemStatus.READY, item.status_message

    window.start_button.click()
    assert window.queue_controller.is_running
    _wait_until(lambda: not window.queue_controller.is_running, "the conversion")
    assert item.status is QueueItemStatus.DONE, window.log_view.toPlainText()
    assert (tmp_path / "sample_converted.mp4").stat().st_size > 0
    assert window.start_button.isEnabled()


def test_track_dialog_returns_the_checked_tracks(
    qt_application: QApplication, movie: MediaInfo
) -> None:
    dialog = TrackSelectionDialog(movie, None, include_subtitles=False)
    assert dialog.selected_stream_indexes() is None

    dialog.track_list.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.selected_stream_indexes() == {0, 2}
