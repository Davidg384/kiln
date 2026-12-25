import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from kiln.gui.widgets.library_panel import LibraryPanel


@pytest.fixture
def panel(qt_application, tmp_path):
    for number in range(1, 6):
        (tmp_path / f"episode-{number}.mkv").write_bytes(b"video")
    library_panel = LibraryPanel(include_subfolders=False)
    library_panel.resize(420, 700)
    library_panel.open_folder(tmp_path)
    library_panel.show()
    qt_application.processEvents()
    yield library_panel
    library_panel.close()


def drag_over_rows(panel: LibraryPanel, first: int, last: int) -> None:
    tree = panel.file_tree

    def name_position(row: int) -> QPoint:
        rect = tree.visualItemRect(tree.topLevelItem(row))
        return QPoint(rect.left() + 100, rect.center().y())

    viewport = tree.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=name_position(first))
    for row in range(first, last + 1):
        QTest.mouseMove(viewport, name_position(row))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=name_position(last))


def checked_rows(panel: LibraryPanel) -> list[int]:
    tree = panel.file_tree
    return [
        row
        for row in range(tree.topLevelItemCount())
        if tree.topLevelItem(row).checkState(0) == Qt.CheckState.Checked
    ]


def test_dragging_selects_rows_to_check_and_uncheck(panel):
    drag_over_rows(panel, 1, 3)
    assert checked_rows(panel) == []
    assert panel.summary_label.text() == "5 videos · 0 checked · 3 selected"

    panel.check_selected_button.click()
    assert checked_rows(panel) == [1, 2, 3]

    drag_over_rows(panel, 2, 3)
    panel.uncheck_selected_button.click()
    assert checked_rows(panel) == [1]


def test_only_the_checked_rows_are_added(panel):
    added = []
    panel.add_paths_requested.connect(lambda paths, root: added.extend(paths))
    drag_over_rows(panel, 0, 1)
    panel.check_selected_button.click()
    panel.add_checked_button.click()
    assert [path.name for path in added] == ["episode-1.mkv", "episode-2.mkv"]


def test_selected_rows_hidden_by_the_filter_are_left_alone(panel):
    drag_over_rows(panel, 0, 4)
    panel.name_filter.setText("episode-2")
    panel.check_selected_button.click()
    panel.name_filter.clear()
    assert checked_rows(panel) == [1]


def test_the_buttons_need_a_selection(panel):
    assert not panel.check_selected_button.isEnabled()
    drag_over_rows(panel, 0, 0)
    assert panel.uncheck_selected_button.isEnabled()
    panel.file_tree.clearSelection()
    assert not panel.uncheck_selected_button.isEnabled()
