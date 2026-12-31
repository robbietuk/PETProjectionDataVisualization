# SPDX-License-Identifier: Apache-2.0
"""A narrow window: the profile plots fold into a pop-out behind a tab, and the slice toolbar stacks. Real
PySide6 + pyqtgraph, offscreen."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from fakes import FakeGateway
from pet_projection_data_visualization.sources import make_demo_source
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.view.pane import PLOT_COLUMN_WIDTH
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LineMode, ViewerViewModel

HALF_SCREEN = 960  # half of a 1920 px screen
WIDE = 1320


@pytest.fixture
def app():
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert isinstance(application, QtWidgets.QApplication)
    return application


@pytest.fixture
def win(app: QtWidgets.QApplication):
    window = ViewerWindow(ViewerViewModel(lambda _source: make_demo_source()))
    window.vm.load("demo")
    window.show()
    _resize(app, window, WIDE)
    yield window
    window.close()
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _resize(app: QtWidgets.QApplication, window: ViewerWindow, width: int, height: int = 840) -> None:
    window.resize(width, height)
    for _ in range(6):
        app.processEvents()


def _left(widget: QtWidgets.QWidget, window: ViewerWindow) -> int:
    return widget.mapTo(window, QtCore.QPoint(0, 0)).x()


def _click(button: QtWidgets.QAbstractButton) -> None:
    QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
    QtWidgets.QApplication.processEvents()


def test_the_window_fits_half_a_full_hd_screen_with_tof_data(win: ViewerWindow, app: QtWidgets.QApplication):
    assert win.vm.pane.tof_available
    _resize(app, win, HALF_SCREEN)
    assert win.width() == HALF_SCREEN and win.minimumSizeHint().width() <= HALF_SCREEN
    for widget in (win.toolbar, win.pane.level_panel, win.pane.plot_panel.tab, win.theme_switch):
        assert widget.isVisible() and _left(widget, win) + widget.width() <= win.width()


def test_the_profiles_fold_away_and_come_back_with_the_width(win: ViewerWindow, app: QtWidgets.QApplication):
    pane, panel = win.pane, win.pane.plot_panel
    assert not panel.folded and pane.plot_column.isVisible() and not panel.tab.isVisible()
    docked_at = _left(pane.plot_column, win)
    _resize(app, win, HALF_SCREEN)
    assert panel.folded and panel.tab.isVisible() and not pane.plot_column.isVisible()
    _resize(app, win, WIDE)
    assert not panel.folded and pane.plot_column.isVisible() and not panel.tab.isVisible()
    assert _left(pane.plot_column, win) == docked_at and pane.plot_column.width() == PLOT_COLUMN_WIDTH


def test_the_tab_pops_the_profiles_out_over_the_window(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    pane, panel = win.pane, win.pane.plot_panel
    image_width = pane.glw.width()
    _click(panel.tab)
    column = pane.plot_column
    assert panel.popped_out and column.isVisible() and panel._shadow.isVisible()
    assert pane.glw.width() == image_width  # it floats: nothing under it moves
    assert _left(column, win) + column.width() <= _left(panel.tab, win)
    middle = column.mapTo(win, column.rect().center())
    under = win.childAt(middle)
    assert under is not None and (under is column or column.isAncestorOf(under))
    _click(panel.tab)
    assert not column.isVisible() and not panel._shadow.isVisible()


def test_the_pop_out_does_not_come_back_without_a_click(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    panel = win.pane.plot_panel
    _click(panel.tab)
    told: list[bool] = []
    panel.openChanged.connect(told.append)
    _resize(app, win, WIDE)  # docked
    assert told == [False] and win.pane.plot_column.isVisible()
    _resize(app, win, HALF_SCREEN)
    assert not panel.popped_out and not panel.tab.isChecked() and not win.pane.plot_column.isVisible()
    _click(panel.tab)
    assert panel.popped_out and win.pane.plot_column.isVisible()


def test_the_pop_out_stays_open_and_follows_the_cursor_on_the_image(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    pane = win.pane
    _click(pane.plot_panel.tab)
    box = pane.plot.vb.sceneBoundingRect()
    pane._on_mouse_moved(QtCore.QPointF(box.x() + box.width() * 0.2, box.y() + box.height() * 0.6))
    first = pane.tof_title.text()
    at = pane.glw.mapFromScene(QtCore.QPointF(box.x() + box.width() * 0.4, box.y() + box.height() * 0.7))
    QtTest.QTest.mouseClick(pane.glw.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=at)
    pane._on_mouse_moved(pane.glw.mapToScene(at))
    assert pane.plot_panel.popped_out and win.vm.pane.frozen_at is not None and pane.tof_title.text() != first


def test_the_readout_is_not_hidden_under_the_pop_out(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    pane = win.pane
    _click(pane.plot_panel.tab)
    box = pane.plot.vb.sceneBoundingRect()
    pane._on_mouse_moved(QtCore.QPointF(box.x() + box.width() * 0.1, box.y() + box.height() * 0.9))
    readout, column = pane.readout, pane.plot_column
    assert readout.isVisible() and _left(readout, win) + readout.width() <= _left(column, win)


def test_esc_releases_the_profiles_first_and_then_closes_the_pop_out(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    _click(win.pane.plot_panel.tab)
    win.vm.pane.toggle_freeze()
    win._on_escape()
    assert win.vm.pane.frozen_at is None and win.pane.plot_panel.popped_out
    win._on_escape()
    assert not win.pane.plot_panel.popped_out and not win.pane.plot_panel.tab.isChecked()


@pytest.mark.parametrize("mode", [LineMode.ROW, LineMode.FREE])
def test_the_line_on_the_image_goes_with_the_folded_profiles(
    win: ViewerWindow, app: QtWidgets.QApplication, mode: LineMode
):
    """It shows where the line profile reads, so without the plot it means nothing. The cross of a frozen LOR stays."""
    pane, vm = win.pane, win.vm.pane
    vm.set_line_mode(mode)
    vm.click_at(2.0, 4.0)
    line = pane.free_roi if mode is LineMode.FREE else pane.line_path
    assert line.isVisible()
    _resize(app, win, HALF_SCREEN)
    assert not line.isVisible() and pane.freeze_marker.isVisible()
    vm.step_active(1)  # another slice does not bring it back
    app.processEvents()
    assert not line.isVisible()
    _click(pane.plot_panel.tab)
    assert line.isVisible()
    _click(pane.plot_panel.tab)
    assert not line.isVisible()
    _resize(app, win, WIDE)
    assert line.isVisible()


def test_no_tab_without_profile_plots(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    _click(win.pane.plot_panel.tab)
    win.vm.pane.set_show_tof_profile(False)
    win.vm.pane.set_show_line_profile(False)
    win.vm.pane.set_show_scanner_view(False)
    app.processEvents()
    panel = win.pane.plot_panel
    assert not panel.isVisible() and not win.pane.plot_column.isVisible() and not panel._shadow.isVisible()
    win.vm.pane.set_show_line_profile(True)
    app.processEvents()
    assert panel.tab.isVisible() and panel.popped_out
    win.vm.pane.set_show_line_profile(False)
    win.vm.pane.set_show_scanner_view(True)  # it has its own place beside the image, so there is nothing to pop out
    app.processEvents()
    assert not panel.isVisible() and win.pane.scanner_view.isVisible()
    _resize(app, win, WIDE)
    assert panel.isVisible() and not panel.tab.isVisible() and win.pane.scanner_view.isVisible()


def _in_view(widget: QtWidgets.QWidget, window: ViewerWindow) -> bool:
    """Is the middle of ``widget`` on screen, not covered by anything?"""
    at = widget.mapTo(window, widget.rect().center())
    seen = window.childAt(at)
    return widget.isVisible() and seen is not None and (seen is widget or widget.isAncestorOf(seen))


def test_the_scanner_view_is_always_on_screen(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.pane
    pane.scanner_view.set_camera(pane.scanner_view.camera.rotated(20, 10))
    camera, shown = pane.scanner_view.camera, pane.scanner_view
    assert _in_view(shown, win)
    for width in (HALF_SCREEN, win.minimumSizeHint().width()):
        _resize(app, win, width)
        assert pane.plot_panel.folded and _in_view(shown, win) and not pane.tof_dock.isVisible()
        image = pane.glw.size()
        _click(pane.plot_panel.tab)
        assert _in_view(shown, win) and _in_view(pane.tof_dock, win)
        assert pane.glw.size() == image  # nothing under the pop-out moves
        _click(pane.plot_panel.tab)
        assert _in_view(shown, win) and pane.glw.size() == image
    _resize(app, win, WIDE)
    assert _in_view(shown, win) and shown.camera == camera
    assert [pane.plot_splitter.widget(i) for i in range(3)] == [pane.scanner_dock, pane.tof_dock, pane.line_dock]


def test_without_a_scanner_view_the_image_takes_its_place(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    pane = win.pane
    with_scanner = pane.glw.width()
    win.vm.pane.set_show_scanner_view(False)
    app.processEvents()
    alone = pane.glw.width()
    assert alone > with_scanner + 150 and pane.plot_panel.tab.isVisible()
    win.vm.pane.set_show_scanner_view(True)
    app.processEvents()
    assert pane.glw.width() == with_scanner


def test_a_note_about_the_scanner_takes_no_room_beside_the_image(win: ViewerWindow, app: QtWidgets.QApplication):
    """Data without a scanner: its one line of explanation is in the pop-out."""
    _resize(app, win, HALF_SCREEN)
    pane, with_scanner = win.pane, win.pane.glw.width()
    win.vm.pane.scanner_note = "no scanner"
    app.processEvents()
    assert pane.glw.width() > with_scanner + 150 and not pane.scanner_dock.isVisible()
    _click(pane.plot_panel.tab)
    assert _in_view(pane.scanner_note, win)


def test_dragged_heights_survive_a_narrow_window(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, WIDE, 1100)
    pane = win.pane
    pane.plot_splitter.setSizes([250, 330, 220])
    app.processEvents()
    heights, saved = pane.plot_splitter.sizes(), pane.plot_heights()
    _resize(app, win, HALF_SCREEN, 1100)
    assert pane.plot_heights() == saved
    _resize(app, win, WIDE, 1100)
    assert pane.plot_splitter.sizes() == heights


def test_the_scanner_view_leaves_the_keys_with_the_slice_when_it_moves(win: ViewerWindow, app: QtWidgets.QApplication):
    _resize(app, win, HALF_SCREEN)
    win.activateWindow()
    freed: list[bool] = []
    win.pane.focusFreed.connect(lambda: freed.append(True))
    win.pane.scanner_view.setFocus()
    win.pane.plot_panel.set_open(True)
    app.processEvents()
    assert freed == [True]


def test_the_scanner_view_gets_the_height_to_spare(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.pane
    before = [card.height() for card in (pane.scanner_dock, pane.tof_dock, pane.line_dock)]
    _resize(app, win, WIDE, 1080)
    after = [card.height() for card in (pane.scanner_dock, pane.tof_dock, pane.line_dock)]
    gained = [b - a for a, b in zip(before, after, strict=True)]
    assert gained[0] >= max(gained[1:]) and before[0] > 200 and pane.scanner_view.height() > 250


def test_the_toolbar_stacks_only_where_it_must(win: ViewerWindow, app: QtWidgets.QApplication):
    row = win.toolbar_row
    assert not row.stacked
    _resize(app, win, HALF_SCREEN)
    assert row.stacked and win.mode_control.geometry().bottom() < win.dim_controls["segment"].geometry().top()
    _resize(app, win, WIDE)
    assert not row.stacked and win.mode_control.geometry().right() < win.dim_controls["segment"].geometry().left()


def test_every_width_shows_everything_and_settles(win: ViewerWindow, app: QtWidgets.QApplication):
    """Dragging the edge of the window back and forth: no width where the layout is cut off or flips to and fro."""
    least = win.minimumSizeHint().width()
    states: dict[int, tuple[bool, bool]] = {}
    for width in (*range(WIDE, least, -23), least, *range(least, WIDE, 23)):
        _resize(app, win, width)
        assert win.width() == width
        assert _left(win.toolbar, win) + win.toolbar.width() <= width
        assert _left(win.pane.level_panel, win) + win.pane.level_panel.width() <= width
        state = (win.pane.plot_panel.folded, win.toolbar_row.stacked)
        assert states.setdefault(width, state) == state
    assert len(set(states.values())) >= 2


def test_long_labels_above_the_image_do_not_widen_the_window(win: ViewerWindow, app: QtWidgets.QApplication):
    """Labels that did not fit made a narrow window wider, for good (#275)."""
    for _ in range(2):  # the plots fold away first
        _resize(app, win, 0)
    least = win.width()
    chips = win.pane.chips
    levels = "Levels locked -1.235e+04 – 1.235e+05  (log)"
    chips.set_chips(["Tangential", "segment -10", "tangential -123", "TOF bin -13", levels, "12345 not finite"])
    _resize(app, win, 0)
    assert win.width() == least and win.pane.title_label.width() > 0
    by_text = {chip.label.text(): chip.label for chip in chips._chips}
    assert by_text[levels].is_elided() and by_text[levels].toolTip()
    _resize(app, win, WIDE)
    assert not any(label.is_elided() for label in by_text.values())


def test_the_heading_shows_the_name_of_a_stir_file_in_a_long_folder(app: QtWidgets.QApplication):
    """The path was shown instead, without its end, so that files of one folder had the same heading (#440)."""
    window = ViewerWindow(ViewerViewModel(lambda obj: open_stir_source(obj, gateway=FakeGateway())))
    path = "/archive/" + "reconstruction/" * 8 + "scan_a.hs"
    window.vm.load(path)
    window.show()
    _resize(app, window, HALF_SCREEN)
    heading = window.pane.title_label
    assert heading.text() == "scan_a.hs" and not heading.is_elided() and heading.toolTip() == path
    window.close()
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
