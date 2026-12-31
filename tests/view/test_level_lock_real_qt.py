# SPDX-License-Identifier: Apache-2.0
"""The level lock in the real window (PySide6 + pyqtgraph, offscreen). Skipped where Qt is not installed."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import CountingSource, one_value_at_axial_0, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.view._compat import override
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ImageType, LevelMode, TofDisplay, ViewerViewModel

Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(scope="module")
def shown_window(app: QtWidgets.QApplication):
    """One shown window for the whole module, like one session (cheaper than a window per test)."""
    w = ViewerWindow(ViewerViewModel(as_is))
    w.resize(1200, 800)
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later module's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def win(shown_window: ViewerWindow, app: QtWidgets.QApplication):
    """The shared window with freshly loaded demo data (adaptive levels, linear display, initial slice)."""
    vm = shown_window.vm
    vm.pane.set_playing(False)
    vm.pane.set_log_display(False)
    assert vm.load(small_demo())
    assert vm.pane.level_mode is LevelMode.ADAPTIVE and vm.pane.slice_mode is ImageType.SINOGRAM
    app.processEvents()
    yield shown_window
    vm.pane.set_playing(False)


def _finish_global_range(win: ViewerWindow):
    """Leave the event loop, and so the pane's timer, to it."""
    deadline = QtCore.QDeadlineTimer(20_000)
    while win.vm.pane.global_range_progress is not None and not deadline.hasExpired():
        QtWidgets.QApplication.processEvents()
    assert win.vm.pane.global_range_progress is None


def _button(win: ViewerWindow, mode):
    return win.level_control._buttons[list(LevelMode).index(mode)]


def _press(widget, key):
    QtTest.QTest.keyClick(widget, key)
    QtWidgets.QApplication.processEvents()


def _colour_bar(win: ViewerWindow):
    """What the user sees of the colour scale: the level region and the colour bar's axis range."""
    return tuple(win.pane.hist.getLevels()), tuple(win.pane.hist.getHistogramRange())


def test_a_level_too_large_for_the_log_display_is_dropped(win: ViewerWindow):
    pane, box = win.vm.pane, win.level_edits["high"]
    pane.set_log_display(True)
    before, text = pane.levels, box.text()
    box.setText("1000")
    _press(box, Key.Key_Return)
    assert pane.levels == before and box.text() == text
    pane.set_log_display(False)  # used to raise "Cannot set range [0.0, inf]"
    assert tuple(win.pane.hist.getLevels()) == pytest.approx(need(pane.levels))


def test_the_level_boxes_say_when_they_are_in_log_units(win: ViewerWindow):
    QtWidgets.QApplication.processEvents()  # the window gets its size
    unit, image = win.pane.level_unit, win.pane.glw.size()
    assert unit.text() == "" and win.level_edits["high"].accessibleDescription() == "Max"
    win.vm.pane.set_log_display(True)
    QtWidgets.QApplication.processEvents()
    assert unit.text() == "in log(1 + x)" and not unit.is_elided()
    assert win.level_edits["high"].accessibleDescription() == "Max, log(1 + x)"
    assert win.pane.glw.size() == image  # the image does not move
    win.vm.pane.set_log_display(False)
    assert unit.text() == ""


def test_the_log_display_does_not_widen_the_smallest_window(win: ViewerWindow):
    level_row = win.pane.level_panel
    QtWidgets.QApplication.processEvents()
    before = level_row.minimumSizeHint().width()
    win.vm.pane.set_log_display(True)
    QtWidgets.QApplication.processEvents()
    assert level_row.minimumSizeHint().width() <= before + 1


def test_toggle_drives_the_view_model_and_follows_it(win: ViewerWindow):
    assert win.level_control.choice() is LevelMode.ADAPTIVE
    _button(win, LevelMode.LOCKED).click()
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    win.vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert win.level_control.choice() is LevelMode.ADAPTIVE and _button(win, LevelMode.ADAPTIVE).isChecked()
    win.vm.pane.set_manual_levels(1.0, 2.0)  # an edit locks: the toggle shows it
    assert win.level_control.choice() is LevelMode.LOCKED


@pytest.mark.filterwarnings("error::RuntimeWarning")
@pytest.mark.parametrize("value", [0.0, 5.0, 1e-30, 1e-37])
def test_the_switch_goes_back_on_a_slice_of_one_value_which_draws_without_warnings(win: ViewerWindow, value):
    assert win.vm.load(one_value_at_axial_0(value))
    win.vm.pane.set_value("axial", 0)
    win.grab()  # paints the image
    _button(win, LevelMode.LOCKED).click()
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE and win.level_control.choice() is LevelMode.ADAPTIVE
    assert _button(win, LevelMode.ADAPTIVE).isChecked() and not _button(win, LevelMode.LOCKED).isChecked()


def test_toggle_has_an_accessible_name_and_tooltip(win: ViewerWindow):
    assert "adaptive or locked" in win.level_control.accessibleName()
    assert "(L)" in win.level_control.toolTip() and "Locked" in win.level_control.toolTip()
    assert win.global_button.accessibleName() and win.global_button.toolTip()


def test_colour_bar_is_identical_while_stepping_views_when_locked(win: ViewerWindow):
    win.vm.pane.set_slice_mode(ImageType.VIEWGRAM)  # views are the stepped index here
    _button(win, LevelMode.LOCKED).click()
    locked = _colour_bar(win)
    assert locked[0] == pytest.approx(win.vm.pane.levels, rel=0, abs=0)
    for view in range(need(win.vm.pane._dataset).info.num_views):
        win.vm.pane.set_value("view", view)
        QtWidgets.QApplication.processEvents()
        assert _colour_bar(win) == locked, view
        assert float(win.level_edits["high"].text()) == pytest.approx(locked[0][1], rel=1e-5)
    for cmd in (
        lambda: win.vm.pane.set_tof_mode(TofDisplay.SUM),
        lambda: win.vm.pane.set_slice_mode(ImageType.TANGENTIAL),
        lambda: win.vm.pane.step("segment", 1),
        lambda: win.vm.pane.set_tof_mode(TofDisplay.BIN),
    ):
        cmd()
        QtWidgets.QApplication.processEvents()
        assert _colour_bar(win) == locked


def test_colour_bar_moves_with_the_slice_when_adaptive(win: ViewerWindow):
    win.vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    levels = set()
    for view in range(need(win.vm.pane._dataset).info.num_views):
        win.vm.pane.set_value("view", view)
        levels.add(tuple(win.pane.hist.getLevels()))
    assert len(levels) > 1


def test_playback_keeps_the_colour_bar_when_locked(win: ViewerWindow):
    win.vm.pane.toggle_level_lock()
    locked = _colour_bar(win)
    play = win.dim_controls["tof"].play_button
    play.click()
    for _ in range(7):
        win._on_timer()
        assert _colour_bar(win) == locked
    play.click()


def test_dragging_the_histogram_while_locked_keeps_the_lock_at_the_new_values(win: ViewerWindow):
    win.vm.pane.toggle_level_lock()
    win.pane.hist.setLevels(0.5, 1.25)
    win.pane.hist.sigLevelChangeFinished.emit(win.pane.hist)
    assert win.vm.pane.level_mode is LevelMode.LOCKED and win.vm.pane.levels == (0.5, 1.25)
    assert win.level_control.choice() is LevelMode.LOCKED
    bar = _colour_bar(win)
    win.vm.pane.set_value("axial", 0)
    assert _colour_bar(win) == bar and bar[0] == (0.5, 1.25)


def test_typing_a_level_while_locked_keeps_the_lock(win: ViewerWindow):
    win.vm.pane.toggle_level_lock()
    edit = win.level_edits["high"]
    edit.setText("1.5")
    edit.editingFinished.emit()
    assert win.vm.pane.level_mode is LevelMode.LOCKED and need(win.vm.pane.levels)[1] == 1.5


def test_global_range_button_locks_at_the_data_set_range(win: ViewerWindow):
    win.global_button.click()
    _finish_global_range(win)
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    assert win.vm.pane.levels == need(win.vm.pane._dataset).global_range(need(win.vm.pane._selection))
    assert win.level_control.choice() is LevelMode.LOCKED
    assert win.global_button.text() == "Global range"


class SlowSource(CountingSource):
    """Each read takes longer than the pane works at a time, so every one is a turn of the event loop."""

    def get_segment(self, segment, tof_bin):
        QtCore.QThread.msleep(60)
        return super().get_segment(segment, tof_bin)


def test_the_window_repaints_while_the_global_range_is_read_and_the_button_cancels(win: ViewerWindow):
    """Issue #125: the window used to stand still until everything was read."""
    src = SlowSource(small_demo())
    assert win.vm.load(src)
    levels, painted = win.vm.pane.levels, []

    class PaintCounter(QtCore.QObject):
        @override
        def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
            if event.type() == QtCore.QEvent.Type.Paint:
                painted.append(win.global_button.text())
            return False

    counter = PaintCounter()
    win.global_button.installEventFilter(counter)
    try:
        win.global_button.click()
        assert "Cancel" in win.global_button.text() and "Cancel" in win.global_button.accessibleName()
        deadline = QtCore.QDeadlineTimer(20_000)
        while len(set(painted)) < 4 and not deadline.hasExpired():
            QtWidgets.QApplication.processEvents()
    finally:
        win.global_button.removeEventFilter(counter)
    assert len(set(painted)) >= 4  # the percentage went up on the screen
    assert win.vm.pane.global_range_progress is not None
    win.global_button.click()
    reads = src.reads
    QtTest.QTest.qWait(150)
    assert src.reads == reads and win.vm.pane.levels == levels and win.vm.pane.level_mode is LevelMode.ADAPTIVE
    assert win.global_button.text() == "Global range" and "Cancel" not in win.global_button.accessibleName()


def test_the_button_keeps_its_size_while_the_global_range_is_read(win: ViewerWindow):
    before = win.pane.level_panel.width(), win.global_button.size()
    timer = win.pane._global_range_timer
    timer.blockSignals(True)  # on Windows sendPostedEvents runs it too, and the small demo is done at once
    try:
        win.global_button.click()
        win.vm.pane.advance_global_range()
        QtWidgets.QApplication.sendPostedEvents()
    finally:
        timer.blockSignals(False)
    assert win.vm.pane.global_range_progress is not None
    assert (win.pane.level_panel.width(), win.global_button.size()) == before
    win.global_button.click()


def test_closing_the_window_ends_the_global_range(win: ViewerWindow):
    w = ViewerWindow(ViewerViewModel(as_is))
    w.vm.load(small_demo())
    w.show()
    w.global_button.click()
    w.close()
    assert w.vm.pane.global_range_progress is None and w.vm.pane.level_mode is LevelMode.ADAPTIVE
    w.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    win.activateWindow()  # the shortcuts of the shared window work in the active window only


def test_unlocking_gives_the_colour_bar_back_to_the_data(win: ViewerWindow):
    win.vm.pane.set_manual_levels(1.0, 2.0)
    win.level_control._buttons[0].click()  # Adaptive
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE
    assert tuple(win.pane.hist.getLevels()) == pytest.approx(win.vm.pane.levels)
    assert win.vm.pane.levels != (1.0, 2.0)


def test_locked_chip_is_shown_in_the_header(win: ViewerWindow):
    assert not any(t.startswith("Levels locked") for t in win.pane.chips.texts())
    win.vm.pane.set_manual_levels(0.0, 3.86)
    assert "Levels locked 0 – 3.86" in win.pane.chips.texts()
    win.vm.pane.toggle_level_lock()
    assert not any(t.startswith("Levels locked") for t in win.pane.chips.texts())


def test_L_toggles_the_lock(win: ViewerWindow):
    play = win.dim_controls["tof"].play_button
    play.setFocus()  # a widget with no use for L
    _press(play, Key.Key_L)
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    seg = win.dim_controls["segment"]._slider  # sliders do not use letters either
    seg.setFocus()
    _press(seg, Key.Key_L)
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE


@pytest.mark.parametrize("widget", ["path_edit", "level_low", "info_view", "colour_map"])
def test_L_is_handed_to_a_focused_text_field_or_combo_not_the_shortcut(win: ViewerWindow, monkeypatch, widget):
    """Drives the shortcut handler directly and records what it forwards (whatever the platform does with
    ShortcutOverride, the handler itself must hand a text widget its key)."""
    target = {
        "path_edit": win.path_edit,
        "level_low": win.level_edits["low"],
        "info_view": win.info_view,
        "colour_map": win.cmap_control._combo,
    }[widget]
    win.rail.open({"path_edit": "data", "info_view": "info"}.get(widget, "display"))  # where the field lives
    target.setFocus()
    QtWidgets.QApplication.processEvents()
    sent = []
    monkeypatch.setattr(
        QtWidgets.QApplication, "sendEvent", staticmethod(lambda obj, ev: sent.append((obj, ev.type(), ev.text())))
    )
    win._on_shortcut(Key.Key_L)
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE
    assert [(o, t) for o, t, _ in sent] == [
        (target, QtCore.QEvent.Type.KeyPress),
        (target, QtCore.QEvent.Type.KeyRelease),
    ]
    assert {text for *_, text in sent} == {"l"}  # the letter is forwarded, so it is still typed


def test_L_forwarded_to_a_text_field_types_the_letter(win: ViewerWindow):
    win.info_view.setReadOnly(False)
    try:
        win.info_view.setPlainText("")
        win.rail.open("info")
        win.info_view.setFocus()
        QtWidgets.QApplication.processEvents()
        win._on_shortcut(Key.Key_L)
        assert win.info_view.toPlainText() == "l" and win.vm.pane.level_mode is LevelMode.ADAPTIVE
    finally:
        win.info_view.setReadOnly(True)  # the window is shared by the whole module


def test_typing_L_into_the_path_box_types_it(win: ViewerWindow):
    win.rail.open("data")
    win.path_edit.setFocus()
    win.path_edit.setText("/data/fi")
    _press(win.path_edit, Key.Key_L)
    assert win.path_edit.text() == "/data/fil" and win.vm.pane.level_mode is LevelMode.ADAPTIVE


# ---- the colour bar's axis when a lock is made ------------------------------------------------------
def _axis(win: ViewerWindow):
    QtWidgets.QApplication.processEvents()
    return tuple(win.pane.hist.getHistogramRange())


def test_locking_from_the_toggle_keeps_the_colour_bar_axis_on_screen(win: ViewerWindow):
    before = _axis(win)
    _button(win, LevelMode.LOCKED).click()
    assert _axis(win) == pytest.approx(before, rel=1e-9)
    win.vm.pane.set_value("axial", 0)
    assert _axis(win) == pytest.approx(before, rel=1e-9)


def test_dragging_the_histogram_while_adaptive_locks_without_moving_the_axis(win: ViewerWindow):
    """The drag ends on sigLevelChangeFinished: the axis must not rescale under the mouse at release."""
    before = _axis(win)
    lo, hi = need(win.vm.pane.levels)
    win.pane.hist.setLevels(lo + 0.25 * (hi - lo), hi - 0.25 * (hi - lo))  # what the drag left on screen
    win.pane.hist.sigLevelChangeFinished.emit(win.pane.hist)
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    assert win.vm.pane.levels == pytest.approx((lo + 0.25 * (hi - lo), hi - 0.25 * (hi - lo)))
    pinned = _axis(win)
    assert pinned == pytest.approx(before, rel=1e-3)  # no visible jump (was rescaled to the levels)
    for view in (0, 3, 5):
        win.vm.pane.set_value("axial", view)
        assert _axis(win) == pinned and tuple(win.pane.hist.getLevels()) == win.vm.pane.levels


def test_typed_levels_fit_the_axis_to_the_new_lock(win: ViewerWindow):
    _button(win, LevelMode.LOCKED).click()
    edit = win.level_edits["high"]
    edit.setText("40")
    edit.editingFinished.emit()
    lo, hi = _axis(win)
    assert need(win.vm.pane.levels)[1] == 40.0 and lo <= need(win.vm.pane.levels)[0] and hi >= 40.0
    assert hi - lo < 1.5 * (40.0 - need(win.vm.pane.levels)[0])  # fitted to the lock, not left at the old axis


def _drag_on_the_plot(win: ViewerWindow, start: QtCore.QPoint, stop: QtCore.QPoint) -> None:
    """Press, move and release the left button. pyqtgraph starts a drag only after the mouse has moved some way."""
    port = win.pane.glw.viewport()
    left, none = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier
    QtTest.QTest.mouseMove(port, start)
    QtTest.QTest.mousePress(port, left, none, start)
    for step in range(1, 11):
        at = QtCore.QPointF(start + (stop - start) * step / 10)
        move = QtCore.QEvent.Type.MouseMove
        event = QtGui.QMouseEvent(move, at, port.mapToGlobal(at), QtCore.Qt.MouseButton.NoButton, left, none)
        QtWidgets.QApplication.sendEvent(port, event)
    QtTest.QTest.mouseRelease(port, left, none, stop)
    QtWidgets.QApplication.processEvents()


def _histogram_and_numbers(win: ViewerWindow) -> tuple[QtCore.QRect, QtCore.QRect]:
    """Where the histogram of the colour bar and the numbers of its axis are, in the image area."""
    hist = win.pane.hist
    box = hist.histogram_box()
    histogram = QtCore.QRectF(box.left, box.top, box.width, box.height)
    numbers = QtCore.QRectF(0.0, box.top, box.left, box.height)
    histogram, numbers = (
        win.pane.glw.mapFromScene(hist.mapToScene(area)).boundingRect() for area in (histogram, numbers)
    )
    return histogram, numbers


def test_the_mouse_on_the_colour_bar_leaves_the_colour_map_alone(win: ViewerWindow, monkeypatch: pytest.MonkeyPatch):
    """The list is the only place to choose a colour map: pyqtgraph's own menu went past the view model (#124)."""
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", -1)  # else it drops moves that come quickly
    hist, port = win.pane.hist, win.pane.glw.viewport()
    before = hist.getLookupTable(64), hist.getLevels(), hist.getHistogramRange()
    bar = win.pane.glw.mapFromScene(hist.mapToScene(hist.strip_rect())).boundingRect()
    assert bar.height() > 100
    for x in (bar.left() + 3, bar.center().x(), bar.right() - 3):
        for y in (bar.top() + 6, bar.center().y(), bar.bottom() - 6):
            at = QtCore.QPoint(x, y)
            assert port.rect().contains(at)
            QtTest.QTest.mouseMove(port, at)
            for button in (QtCore.Qt.MouseButton.RightButton, QtCore.Qt.MouseButton.LeftButton):
                QtTest.QTest.mouseClick(port, button, pos=at)
            QtTest.QTest.mouseDClick(port, QtCore.Qt.MouseButton.LeftButton, pos=at)
            _drag_on_the_plot(win, at, QtCore.QPoint(x, bar.center().y() + 40))
            assert QtWidgets.QApplication.activePopupWidget() is None
    table, *ranges = before
    np.testing.assert_array_equal(hist.getLookupTable(64), table)
    assert [hist.getLevels(), hist.getHistogramRange()] == ranges
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE


def test_a_right_click_beside_the_colour_bar_opens_no_menu(win: ViewerWindow):
    """*Y axis > Invert* of pyqtgraph's menu turned the numbers upside down, but not the colours (#311)."""
    port = win.pane.glw.viewport()
    for area in _histogram_and_numbers(win):
        for y in (area.top() + 6, area.center().y(), area.bottom() - 6):
            at = QtCore.QPoint(area.center().x(), y)
            assert port.rect().contains(at)
            QtTest.QTest.mouseMove(port, at)
            QtTest.QTest.mouseClick(port, QtCore.Qt.MouseButton.RightButton, pos=at)
            popup = QtWidgets.QApplication.activePopupWidget()
            if popup is not None:
                popup.close()  # or it would take the clicks of the next tests
            assert popup is None


@pytest.mark.parametrize("on_the_numbers", [False, True])
@pytest.mark.parametrize("locked", [False, True])
def test_a_double_click_on_the_histogram_takes_back_a_zoom(win: ViewerWindow, locked, on_the_numbers):
    """The menu with *View All* is gone, and the wheel can zoom until the levels are a sliver."""
    hist, port, pane = win.pane.hist, win.pane.glw.viewport(), win.vm.pane
    if locked:
        pane.set_manual_levels(0.5, 40.0)
    else:
        hist.autoHistogramRange()  # the window is shared: an earlier test may have left a zoom
    QtWidgets.QApplication.processEvents()
    levels, fitted = pane.levels, hist.getHistogramRange()
    hist.setHistogramRange(-500.0, 500.0)
    at = _histogram_and_numbers(win)[on_the_numbers].center()
    for act in (QtTest.QTest.mouseClick, QtTest.QTest.mouseDClick, QtTest.QTest.mouseRelease):
        act(port, QtCore.Qt.MouseButton.LeftButton, pos=at)  # QTest's double click leaves the button down
    QtWidgets.QApplication.processEvents()
    assert hist.getHistogramRange() == pytest.approx(fitted)
    assert pane.levels == levels and pane.level_mode is (LevelMode.LOCKED if locked else LevelMode.ADAPTIVE)
    assert pane.frozen_at is None


def test_dragging_a_level_handle_with_the_mouse_still_locks_the_levels(
    win: ViewerWindow, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", -1)
    lo, hi = need(win.vm.pane.levels)
    hist = win.pane.hist
    start, stop = (win.pane.glw.mapFromScene(hist.mapToScene(hist.place_of(level))) for level in (hi, (lo + hi) / 2))
    _drag_on_the_plot(win, start, stop)
    new_lo, new_hi = need(win.vm.pane.levels)
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    assert new_lo == pytest.approx(lo) and new_hi == pytest.approx((lo + hi) / 2, abs=0.05 * (hi - lo))
