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
from kiln.gui.queue.model import QueueColumn
from kiln.gui.widgets.settings_panel import SettingsPanel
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


def test_sources_are_kept_unless_another_choice_is_made(
    qt_application: QApplication,
) -> None:
    panel = SettingsPanel(AppSettings())
    combo = panel.source_action_combo
    assert combo.currentData() == "keep" and combo.isEnabled()
    assert not panel.output_settings().delete_source

    choices = {}
    for index in range(combo.count()):
        combo.setCurrentIndex(index)
        output = panel.output_settings()
        choices[combo.currentData()] = (output.delete_source, output.use_recycle_bin)
        reloaded = SettingsPanel(AppSettings(output=output))
        assert reloaded.source_action_combo.currentData() == combo.currentData()
    assert choices == {"keep": (False, True), "recycle": (True, True), "delete": (True, False)}


def test_deleting_the_source_after_ocr_is_a_choice_that_needs_deleting_on(
    qt_application: QApplication,
) -> None:
    panel = SettingsPanel(AppSettings())
    checkbox = panel.delete_source_after_ocr
    assert not checkbox.isChecked() and not checkbox.isEnabled()

    panel.source_action_combo.setCurrentIndex(panel.source_action_combo.findData("recycle"))
    assert checkbox.isEnabled()
    checkbox.setChecked(True)
    output = panel.output_settings()
    assert output.delete_source_after_ocr
    assert SettingsPanel(AppSettings(output=output)).delete_source_after_ocr.isChecked()


@pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed")
def test_queue_converts_an_added_file(
    open_window: Callable[[FFmpegTools], MainWindow],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    revealed: list[tuple[Path, bool]] = []
    monkeypatch.setattr(
        main_window,
        "reveal_in_file_manager",
        lambda path, select=True: revealed.append((path, select)),
    )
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
    model = window.queue_model
    time_column = model.index(0, QueueColumn.TIME_ESTIMATE)
    assert model.data(time_column).startswith("≈ ")
    assert "25 fps" in model.data(model.index(0, QueueColumn.VIDEO))
    assert window.queue_panel.time_tile.value.startswith("≈ ")

    window.queue_panel.table.selectRow(0)
    window.queue_panel.open_folder_button.click()
    assert revealed == [(tmp_path, False)]

    window.start_button.click()
    assert window.queue_controller.is_running
    _wait_until(lambda: not window.queue_controller.is_running, "the conversion")
    assert item.status is QueueItemStatus.DONE, window.log_view.toPlainText()
    assert (tmp_path / "sample_converted.mp4").stat().st_size > 0
    assert window.start_button.isEnabled()
    assert model.data(time_column) == "—"
    assert window.queue_panel.time_tile.value == "—"

    window.queue_panel.table.selectRow(0)
    window.queue_panel.open_folder_button.click()
    assert revealed[-1] == (tmp_path / "sample_converted.mp4", True)


def test_track_dialog_returns_the_checked_tracks(
    qt_application: QApplication, movie: MediaInfo
) -> None:
    dialog = TrackSelectionDialog(movie, None, include_subtitles=False)
    assert dialog.selected_stream_indexes() is None

    dialog.track_list.item(1).setCheckState(Qt.CheckState.Unchecked)
    assert dialog.selected_stream_indexes() == {0, 2}


def test_bflix_preset_disables_the_format_choices_and_warns_without_an_output_folder(
    open_window: Callable[[FFmpegTools], MainWindow],
) -> None:
    window = open_window(FFmpegTools("missing-ffmpeg", "missing-ffprobe"))
    panel = window.settings_panel
    format_controls = (
        panel.container_combo,
        panel.video_codec_combo,
        panel.audio_codec_combo,
        panel.keep_all_audio,
        panel.keep_subtitles,
        panel.filename_suffix_edit,
    )
    assert all(control.isEnabled() for control in format_controls)
    assert not panel.bflix_output_warning.isVisible()

    panel.bflix.setChecked(True)
    assert not any(control.isEnabled() for control in format_controls)
    for control in (panel.compression_slider, panel.speed_slider, panel.resolution_combo):
        assert control.isEnabled()
    assert panel.bflix_output_warning.isVisible()
    assert panel.encode_settings().bflix
    assert panel.encode_settings().bflix_min_saving_percent == 20

    panel.output_to_custom_folder.setChecked(True)
    assert not panel.bflix_output_warning.isVisible()


@pytest.mark.skipif(INSTALLED_TOOLS is None, reason="FFmpeg is not installed")
def test_queue_skips_a_file_that_bflix_already_plays(
    open_window: Callable[[FFmpegTools], MainWindow], tmp_path: Path
) -> None:
    assert INSTALLED_TOOLS is not None
    source = tmp_path / "episode.mp4"
    subprocess.run(
        [
            INSTALLED_TOOLS.ffmpeg_path,
            *("-hide_banner", "-loglevel", "error"),
            *("-f", "lavfi", "-i", "testsrc2=s=320x240:r=25:d=1"),
            *("-c:v", "libx264", "-preset", "ultrafast", "-movflags", "+faststart", str(source)),
        ],
        check=True,
    )
    original = source.read_bytes()
    window = open_window(INSTALLED_TOOLS)
    window.settings_panel.bflix.setChecked(True)
    window.settings_panel.bflix_min_saving.setValue(90)

    window.library_panel.add_paths_requested.emit([source], None)
    (item,) = window.queue_model.items
    _wait_until(lambda: item.status is not QueueItemStatus.PROBING, "ffprobe")
    window.start_button.click()
    _wait_until(lambda: not window.queue_controller.is_running, "the queue")

    assert item.status is QueueItemStatus.SKIPPED, window.log_view.toPlainText()
    assert item.status_message.startswith("Already fine · Copied video: AV1 would")
    assert source.read_bytes() == original
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == ["episode.mp4"]
