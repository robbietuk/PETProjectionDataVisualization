# SPDX-License-Identifier: Apache-2.0
"""The controls of the window, used as a person would, and checked against what is behind them.

Qt's own test tool, QTest, sends the clicks, drags and keys inside Qt (offscreen, like the other view tests):
nothing touches a real mouse, keyboard or screen. Each test uses a control where it is on the window, then asks the
view model whether its value changed and, for anything that picks a slice, whether the image now holds that slice of
the source data. So a control that is hidden, covered, disabled or not connected fails its test.

Other files cover the keyboard shortcuts, the theme switch, the recent files, the error banner, the free profile line,
the folded profiles and the mouse on the TOF plot.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from fakes import non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.app import write_file
from pet_projection_data_visualization.model import ProjDataset, SliceMode
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.view.slider import JumpSlider, LimitLabel
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import (
    EMPTY_PAGE_HINT,
    PATH_PLACEHOLDER,
    ImageType,
    LevelMode,
    LineMode,
    PlayMode,
    TofDisplay,
    ViewerViewModel,
)

LEFT = QtCore.Qt.MouseButton.LeftButton
Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class Files:
    """Stands in for the disk: any path, and the demo, opens as the small demo data. Remembers what was asked for."""

    def __init__(self) -> None:
        self.opened: list[object] = []

    def open(self, path: object) -> ArraySource:
        self.opened.append(path)
        return small_demo()

    def demo(self) -> ArraySource:
        self.opened.append("demo")
        return small_demo()

    def as_source(self, what: object) -> ArraySource:
        """The view model's source factory: gets paths, and the source of the demo once it is made."""
        return what if isinstance(what, ArraySource) else self.open(what)


@pytest.fixture
def files():
    return Files()


@pytest.fixture
def empty_win(app: QtWidgets.QApplication, files: Files):
    """The window before any data is loaded, in the theme the viewer starts with."""
    w = ViewerWindow(ViewerViewModel(files.as_source, demo_factory=files.demo, write_file=write_file))
    w.resize(1320, 840)
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def win(empty_win: ViewerWindow, app: QtWidgets.QApplication):
    assert empty_win.vm.load_demo()
    for _ in range(3):  # the toolbar gets its rows, then its height, then their places
        app.processEvents()
    return empty_win


# ---- a person at the window ------------------------------------------------------------------------------------
def _reach(widget: QtWidgets.QWidget, pos: QtCore.QPoint) -> None:
    """A click at ``pos`` would really get to ``widget``: it is shown, enabled, and nothing lies over it."""
    __tracebackhide__ = True
    window = widget.window()
    assert widget.isVisible() and widget.isEnabled(), f"{widget} is hidden or disabled"
    hit = window.childAt(widget.mapTo(window, pos))
    assert hit is widget, f"{hit} lies over {widget}"


def _scroll_to(widget: QtWidgets.QWidget) -> None:
    """As a person would: the column with the 3D view and the profile plots is often taller than the window."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QtWidgets.QScrollArea):
            parent.ensureWidgetVisible(widget)
            QtWidgets.QApplication.processEvents()
        parent = parent.parentWidget()


def _click(widget: QtWidgets.QWidget, pos: QtCore.QPoint | None = None) -> None:
    pos = pos or widget.rect().center()
    _scroll_to(widget)
    _reach(widget, pos)
    QTest.mouseClick(widget, LEFT, pos=pos)
    QtWidgets.QApplication.processEvents()


def _click_button(parent: QtWidgets.QWidget, text: str) -> None:
    _click(next(b for b in parent.findChildren(QtWidgets.QPushButton) if b.text() == text))


def _click_switch(switch: QtWidgets.QAbstractButton) -> None:
    _click(switch, QtCore.QPoint(10, switch.height() // 2))  # on the knob: the row is wider than the switch


def _type(box: QtWidgets.QWidget, text: str) -> None:
    """Click into a box, replace what is there, and press Enter."""
    line = box.findChild(QtWidgets.QLineEdit) or box
    _click(line)
    QTest.keyClick(line, Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(line, text)
    QTest.keyClick(line, Key.Key_Return)
    QtWidgets.QApplication.processEvents()


def _move_with_button_down(widget: QtWidgets.QWidget, pos: QtCore.QPointF) -> None:
    none = QtCore.Qt.KeyboardModifier.NoModifier
    move = QtCore.QEvent.Type.MouseMove
    event = QtGui.QMouseEvent(move, pos, widget.mapToGlobal(pos), QtCore.Qt.MouseButton.NoButton, LEFT, none)
    QtWidgets.QApplication.sendEvent(widget, event)


def _drag(widget: QtWidgets.QWidget, start: QtCore.QPoint, stop: QtCore.QPoint) -> None:
    _reach(widget, start)
    QTest.mouseMove(widget, start)
    QTest.mousePress(widget, LEFT, pos=start)
    for i in range(1, 11):
        _move_with_button_down(widget, QtCore.QPointF(start + (stop - start) * i / 10))
        QTest.qWait(15)  # pyqtgraph drops moves that follow too soon
    QTest.mouseRelease(widget, LEFT, pos=stop)
    QtWidgets.QApplication.processEvents()


def _wait_for(condition: Callable[[], bool]) -> bool:
    """Run the event loop until ``condition()``, for at most 5 seconds. PySide6 has no ``QTest.qWaitFor``."""
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        QTest.qWait(10)
    return condition()


def _knob(slider: QtWidgets.QSlider) -> QtCore.QPoint:
    option = QtWidgets.QStyleOptionSlider()
    slider.initStyleOption(option)
    style = QtWidgets.QStyle
    part = style.SubControl.SC_SliderHandle
    return slider.style().subControlRect(style.ComplexControl.CC_Slider, option, part, slider).center()


def _slider(win: ViewerWindow, dim: str) -> QtWidgets.QSlider:
    return need(win.dim_controls[dim].findChild(QtWidgets.QSlider))


def _on_image(win: ViewerWindow, fx: float, fy: float) -> QtCore.QPoint:
    """The point at the fractions ``(fx, fy)`` of the image, on the widget that gets its mouse events."""
    box = win.pane.plot.vb.sceneBoundingRect()
    return win.pane.glw.mapFromScene(QtCore.QPointF(box.x() + fx * box.width(), box.y() + fy * box.height()))


def _drawn(win: ViewerWindow) -> list[list[QtGui.QColor]]:
    """The colour on the window in the middle of every pixel of the data, by row and column."""
    picture = win.pane.glw.grab().toImage()
    rows, cols = need(win.vm.pane.image).data.shape
    ratio = picture.devicePixelRatio()
    return [
        [picture.pixelColor(_on_image(win, (c + 0.5) / cols, (r + 0.5) / rows) * ratio) for c in range(cols)]
        for r in range(rows)
    ]


def _assert_drawn(win: ViewerWindow, data: np.ndarray) -> None:
    """The picture on the window is light where ``data`` is high."""
    __tracebackhide__ = True
    lightness = [colour.lightnessF() for row in _drawn(win) for colour in row]
    # every colour map used here gets lighter with the value, though not evenly
    assert np.corrcoef(lightness, data.ravel())[0, 1] > 0.8, "the picture does not look like the data"


def _brightest(win: ViewerWindow) -> tuple[int, int]:
    """The row and column of the highest value of the image."""
    row, col = np.unravel_index(int(need(win.vm.pane.image).data.argmax()), need(win.vm.pane.image).data.shape)
    return int(row), int(col)


def _at_pixel(win: ViewerWindow, row: int, col: int) -> QtCore.QPoint:
    rows, cols = need(win.vm.pane.image).data.shape
    return _on_image(win, (col + 0.5) / cols, (row + 0.5) / rows)


def _choose_from_menu(win: ViewerWindow, menu_name: str, entry: str) -> None:
    bar = win.menu_bar
    title = next(a for a in bar.actions() if a.text() == menu_name)
    _click(bar, bar.actionGeometry(title).center())
    menu = QtWidgets.QApplication.activePopupWidget()
    assert isinstance(menu, QtWidgets.QMenu)
    action = next(a for a in menu.actions() if a.text() == entry)
    QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(action).center())


def _assert_shows_the_selected_slice(win: ViewerWindow) -> None:
    """The view model's image, and the pixels drawn on the window, are the selected slice of the source data."""
    __tracebackhide__ = True
    pane, source = win.vm.pane, small_demo()
    sel, image = need(pane._selection), need(pane.image)
    segment = source.get_segment(sel.segment, sel.tof)  # views x axial positions x tangential positions
    first = source.info.axial_range(sel.segment)[0]
    expected = {
        SliceMode.SINOGRAM: lambda: segment[:, sel.axial - first, :],
        SliceMode.VIEWGRAM: lambda: segment[sel.view - source.info.min_view, :, :],
        SliceMode.TANGENTIAL: lambda: segment[:, :, sel.tangential - source.info.min_tangential],
    }[sel.slice_mode]()
    np.testing.assert_allclose(image.data, expected)
    _assert_drawn(win, expected)


# ---- choosing the slice ----------------------------------------------------------------------------------------
IMAGE_OF = {"segment": ImageType.SINOGRAM, "tof": ImageType.SINOGRAM} | {
    SliceMode[m.name].fixed_dimension: m for m in ImageType
}
DIMS = pytest.mark.parametrize("dim", sorted(IMAGE_OF))


def _choose_image_with(win: ViewerWindow, dim: str) -> None:
    """Show an image type whose toolbar has a row for ``dim``."""
    win.vm.pane.set_slice_mode(IMAGE_OF[dim])
    QtWidgets.QApplication.processEvents()


@DIMS
def test_dragging_a_slider_changes_the_value_and_the_slice(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    slider, row = _slider(win, dim), win.vm.pane.dimension(dim)
    middle = slider.height() // 2
    _drag(slider, _knob(slider), QtCore.QPoint(slider.width() - 1, middle))
    assert need(win.vm.pane._selection).get(dim) == row.hi
    _assert_shows_the_selected_slice(win)
    _drag(slider, _knob(slider), QtCore.QPoint(0, middle))
    assert need(win.vm.pane._selection).get(dim) == row.lo
    _assert_shows_the_selected_slice(win)


@DIMS
def test_a_click_on_a_slider_jumps_there_in_one_change(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    slider, row = _slider(win, dim), win.vm.pane.dimension(dim)
    seen: list[int] = []
    win.dim_controls[dim].userChanged.connect(seen.append)
    middle = slider.height() // 2
    for x, expected in ((slider.width() - 1, row.hi), (0, row.lo)):
        seen.clear()
        _click(slider, QtCore.QPoint(x, middle))
        assert seen == [expected]
        assert need(win.vm.pane._selection).get(dim) == expected
        _assert_shows_the_selected_slice(win)
    x = slider.width() * 2 // 3
    _click(slider, QtCore.QPoint(x, middle))
    one_step = slider.width() / (row.hi - row.lo)
    assert abs(_knob(slider).x() - x) <= one_step / 2 + 1, "the handle is not at the value nearest to the click"
    assert not slider.isSliderDown()


def test_a_click_is_one_change_also_when_the_mouse_reports_the_same_place_again(win: ViewerWindow):
    """With more values than pixels, as in real data. A scaled screen reports moves of less than one pixel."""
    slider = JumpSlider(win)  # in the window, for its style sheet
    slider.setGeometry(0, 0, 200, 20)
    slider.show()
    slider.setRange(-172, 171)
    seen: list[int] = []
    slider.valueChanged.connect(seen.append)
    for start in (slider.minimum(), slider.maximum()):
        for x in range(slider.width()):
            slider.setValue(start)
            if slider._handle().contains(x, 10):
                continue  # this drags the handle
            seen.clear()
            QTest.mousePress(slider, LEFT, pos=QtCore.QPoint(x, 10))
            _move_with_button_down(slider, QtCore.QPointF(x, 10))
            QTest.mouseRelease(slider, LEFT, pos=QtCore.QPoint(x, 10))
            assert len(seen) == 1, f"a click at {x} went to {seen}"


def test_a_left_press_while_another_button_is_down_does_nothing(win: ViewerWindow):
    slider = _slider(win, "axial")
    before = slider.value()
    pos = QtCore.QPointF(2, slider.height() // 2)
    both = LEFT | QtCore.Qt.MouseButton.RightButton
    none = QtCore.Qt.KeyboardModifier.NoModifier
    press = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseButtonPress, pos, slider.mapToGlobal(pos), LEFT, both, none)
    QtWidgets.QApplication.sendEvent(slider, press)
    assert slider.value() == before and not slider.isSliderDown()


def test_a_slider_can_be_dragged_on_from_where_it_was_clicked(win: ViewerWindow):
    slider, row = _slider(win, "segment"), win.vm.pane.dimension("segment")
    middle = slider.height() // 2
    # few segments: between two of them, the handle does not reach the mouse
    start = _knob(slider).x() + slider.width() // (row.hi - row.lo) * 2 // 5
    _drag(slider, QtCore.QPoint(start, middle), QtCore.QPoint(slider.width() - 1, middle))
    assert need(win.vm.pane._selection).segment == row.hi
    _drag(slider, QtCore.QPoint(start, middle), QtCore.QPoint(0, middle))
    assert need(win.vm.pane._selection).segment == row.lo


@DIMS
def test_while_the_button_stays_down_after_a_click_the_slider_follows_the_mouse(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    slider, row = _slider(win, dim), win.vm.pane.dimension(dim)
    seen: list[int] = []
    win.dim_controls[dim].userChanged.connect(seen.append)
    middle, left, right = slider.height() // 2, slider.width() // 5, slider.width() - 1
    QTest.mousePress(slider, LEFT, pos=QtCore.QPoint(left, middle))
    assert len(seen) == 1 and row.lo <= seen[0] < row.value, "the press itself goes to the mouse"
    pressed = seen[0]
    for x in [*range(left, right, 5), right, *range(right, 0, -5), 0]:  # to the right end, and back to the left one
        _move_with_button_down(slider, QtCore.QPointF(x, middle))
    QTest.mouseRelease(slider, LEFT, pos=QtCore.QPoint(0, middle))
    assert seen == [*range(pressed, row.hi + 1), *range(row.hi - 1, row.lo - 1, -1)], "a value was passed over"
    assert not slider.isSliderDown()
    _assert_shows_the_selected_slice(win)


@DIMS
def test_the_ends_of_a_slider_show_its_lowest_and_highest_value(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    control, row = win.dim_controls[dim], win.vm.pane.dimension(dim)
    ends = control.findChildren(LimitLabel)
    assert [end.text() for end in ends] == [str(row.lo), str(row.hi)]
    assert all(end.isVisible() for end in ends)
    assert ends[0].geometry().right() < _slider(win, dim).x() < ends[1].x()


def test_the_limits_follow_the_segment_and_the_sliders_stay_in_line(win: ViewerWindow):
    pane, axial = win.vm.pane, win.dim_controls["axial"]
    before = pane.dimension("axial")
    pane.set_value("segment", pane.dimension("segment").hi)
    QtWidgets.QApplication.processEvents()
    after = pane.dimension("axial")
    assert (after.lo, after.hi) != (before.lo, before.hi)
    assert [end.text() for end in axial.findChildren(LimitLabel)] == [str(after.lo), str(after.hi)]
    assert len({_slider(win, dim).x() for dim in ("segment", "axial", "tof")}) == 1


@DIMS
def test_the_step_buttons_and_the_value_box_change_the_value_and_the_slice(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    row, pane = win.dim_controls[dim], win.vm.pane
    start = pane.dimension(dim)
    _click_button(row, "‹")
    assert need(pane._selection).get(dim) == start.value - 1
    _click_button(row, "›")
    _assert_shows_the_selected_slice(win)
    assert need(pane._selection).get(dim) == start.value
    _type(need(row.findChild(QtWidgets.QSpinBox)), str(start.hi))
    while win._step_timer.isActive():  # the picture is drawn a moment after the value (STEP_WAIT_MS)
        QTest.qWait(5)
    assert need(pane._selection).get(dim) == start.hi
    _assert_shows_the_selected_slice(win)


@DIMS
def test_a_play_button_moves_through_the_slices(win: ViewerWindow, dim):
    _choose_image_with(win, dim)
    pane, play = win.vm.pane, win.dim_controls[dim].play_button
    pane.set_fps(30)
    start = need(pane._selection).get(dim)
    _click(play)
    assert pane.playing and pane.play_axis == dim
    assert _wait_for(lambda: need(pane._selection).get(dim) != start), "nothing moved"
    _click(play)
    assert not pane.playing
    _assert_shows_the_selected_slice(win)


@pytest.mark.parametrize("mode", [ImageType.VIEWGRAM, ImageType.TANGENTIAL, ImageType.SINOGRAM])
def test_clicking_an_image_type_shows_that_slice(win: ViewerWindow, mode):
    if mode is ImageType.SINOGRAM:  # the one shown at the start
        win.vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    _click_button(win.mode_control, mode.name.capitalize())
    assert win.vm.pane.slice_mode is mode
    _assert_shows_the_selected_slice(win)


@pytest.mark.parametrize("mode", [TofDisplay.SUM, TofDisplay.MEAN, TofDisplay.MAX])
def test_clicking_a_tof_mode_reduces_the_tof_bins(win: ViewerWindow, mode):
    _click_button(win.tof_mode_control, mode.name.capitalize())
    pane, source = win.vm.pane, small_demo()
    assert pane.tof_mode is mode
    sel = need(pane._selection)
    axial = sel.axial - source.info.axial_range(sel.segment)[0]
    bins = np.stack([source.get_segment(sel.segment, k)[:, axial, :] for k in source.info.tof_bins])
    reduce = {TofDisplay.SUM: bins.sum, TofDisplay.MEAN: bins.mean, TofDisplay.MAX: bins.max}[mode]
    np.testing.assert_allclose(need(pane.image).data, reduce(axis=0), rtol=1e-5)
    _assert_drawn(win, reduce(axis=0))


def test_the_collapse_switch_shows_tof_data_like_non_tof_data(win: ViewerWindow):
    pane, source = win.vm.pane, small_demo()
    _click_switch(win.collapse_tof_switch)
    assert pane.collapse_tof and win.collapse_tof_switch.isChecked()
    sel = need(pane._selection)
    axial = sel.axial - source.info.axial_range(sel.segment)[0]
    total = np.sum([source.get_segment(sel.segment, k)[:, axial, :] for k in source.info.tof_bins], axis=0)
    np.testing.assert_allclose(need(pane.image).data, total, rtol=1e-5)
    _assert_drawn(win, total)
    tof_only = (win.dim_controls["tof"], win.pane.tof_dock, win.pane.overlay_switch)
    assert not any(widget.isVisible() for widget in tof_only) and not win.tof_profile_switch.isEnabled()
    _click_switch(win.collapse_tof_switch)
    assert not pane.collapse_tof and pane.tof_mode is TofDisplay.BIN
    assert all(widget.isVisible() for widget in tof_only) and win.tof_profile_switch.isEnabled()


def test_the_collapse_key_does_what_the_switch_does_and_leaves_space_to_play(win: ViewerWindow):
    slider = _slider(win, "tof")
    slider.setFocus()  # it goes away with its row: the focus must not go on to a button, which Space would press
    QTest.keyClick(slider, Key.Key_T)
    assert win.vm.pane.collapse_tof and win.collapse_tof_switch.isChecked()
    assert win.focusWidget() is win.pages
    QTest.keyClick(win.pages, Key.Key_Space)
    assert win.vm.pane.play_axis == "axial"
    QTest.keyClick(win.pages, Key.Key_Space)
    QTest.keyClick(win.pages, Key.Key_T)
    assert not win.vm.pane.collapse_tof and not win.collapse_tof_switch.isChecked()


@pytest.mark.parametrize("which", ["per TOF bin", "TOF profile", "TOF plot"])
def test_collapsing_tof_takes_the_focus_off_what_it_hides(win: ViewerWindow, which):
    win.rail.open("settings")
    widget = {
        "per TOF bin": win.pane.overlay_switch,
        "TOF profile": win.tof_profile_switch,
        "TOF plot": win.pane.tof_plot,
    }[which]
    widget.setFocus()
    assert win.focusWidget() is widget
    QTest.keyClick(widget, Key.Key_T)
    assert win.vm.pane.collapse_tof and win.focusWidget() is win.pages  # where Space plays


@pytest.mark.parametrize("width", [1320, 960])
def test_the_collapse_switch_stays_under_the_mouse(win: ViewerWindow, width):
    win.resize(width, 840)
    for _ in range(5):
        QtWidgets.QApplication.processEvents()

    def places() -> list[QtCore.QRect]:
        shown = (win.collapse_tof_switch, win.toolbar, win.pane.glw)
        return [QtCore.QRect(w.mapTo(win, QtCore.QPoint(0, 0)), w.size()) for w in shown]

    before = places()
    for _ in range(2):
        _click_switch(win.collapse_tof_switch)
        for _ in range(5):
            QtWidgets.QApplication.processEvents()
        assert places() == before


def test_only_tof_data_has_the_collapse_switch(win: ViewerWindow):
    assert win.collapse_tof_switch.isVisible()
    win.vm.pane.show_dataset(ProjDataset(non_tof_source()))
    assert not win.collapse_tof_switch.isVisible()
    QTest.keyClick(win.pages, Key.Key_T)
    assert not win.vm.pane.collapse_tof  # nothing on screen would show that the key did something


# ---- the image and its colours ---------------------------------------------------------------------------------
def test_moving_over_the_image_reads_the_value_there(win: ViewerWindow):
    pane, image = win.vm.pane, need(win.vm.pane.image)
    row, col = _brightest(win)
    port = win.pane.glw.viewport()
    away = _at_pixel(win, row, col) + QtCore.QPoint(9, 9)
    QTest.mouseMove(port, away)  # Qt sends no move to where the mouse was last
    QTest.qWait(25)  # pyqtgraph drops a move that comes within 10 ms of the last one
    pos = _at_pixel(win, row, col)  # only now: the first move can still change the layout
    _reach(port, pos)
    QTest.mouseMove(port, pos)
    value = pytest.approx(float(image.data[row, col]), rel=1e-3)
    assert _wait_for(lambda: float(dict(pane.readout).get("Value", "nan")) == value), f"it reads {pane.readout}"
    assert win.pane.readout.isVisible()


def test_dragging_the_top_of_the_colour_bar_lowers_the_top_level(win: ViewerWindow):
    pane, hist, glw = win.vm.pane, win.pane.hist, win.pane.glw
    low, high = need(pane.levels)

    def at(level: float) -> QtCore.QPoint:
        x = hist.vb.sceneBoundingRect().center().x()
        return glw.mapFromScene(QtCore.QPointF(x, hist.vb.mapViewToScene(QtCore.QPointF(0.0, level)).y()))

    _drag(glw.viewport(), at(high), at((low + high) / 2))
    assert pane.level_mode is LevelMode.LOCKED
    assert need(pane.levels) == pytest.approx((low, (low + high) / 2), abs=(high - low) * 0.05)


def test_the_level_controls_change_the_levels(win: ViewerWindow):
    pane = win.vm.pane
    _type(win.level_edits["high"], "50")
    assert pane.level_mode is LevelMode.LOCKED and need(pane.levels)[1] == 50
    _type(win.level_edits["low"], "5")
    assert need(pane.levels) == (5, 50)
    _click_button(win.level_control, "Adaptive")
    assert pane.level_mode is LevelMode.ADAPTIVE and need(pane.levels) != (5, 50)
    _click_button(win.level_control, "Locked")
    assert pane.level_mode is LevelMode.LOCKED
    _click(win.global_button)
    assert _wait_for(lambda: pane.global_range_progress is None)
    source = small_demo()
    bins = [source.get_segment(s, k) for s in source.info.segments for k in source.info.tof_bins]
    assert need(pane.levels) == pytest.approx((min(b.min() for b in bins), max(b.max() for b in bins)))


def test_cancelling_the_global_range_with_a_level_still_being_typed_keeps_that_level(win: ViewerWindow):
    """The press takes the typed level, which ends the global range. The click must not start another."""
    pane = win.vm.pane
    _click(win.level_edits["high"])
    QTest.keyClick(win.level_edits["high"], Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(win.level_edits["high"], "12")
    pane.lock_global_range()
    win.pane._global_range_timer.stop()  # it could finish the small demo before the click
    QTest.mouseClick(win.global_button, LEFT)
    assert pane.global_range_progress is None
    assert pane.level_mode is LevelMode.LOCKED and need(pane.levels)[1] == 12
    _click(win.global_button)  # the next click starts it again
    assert _wait_for(lambda: pane.global_range_progress is None)
    assert need(pane.levels)[1] != 12


def test_a_press_on_cancel_let_go_elsewhere_does_not_stop_the_next_start(win: ViewerWindow):
    pane, button = win.vm.pane, win.global_button
    pane.lock_global_range()
    QTest.mousePress(button, LEFT)
    QTest.mouseMove(button, QtCore.QPoint(-50, -50))
    QTest.mouseRelease(button, LEFT, pos=QtCore.QPoint(-50, -50))
    assert _wait_for(lambda: pane.global_range_progress is None)
    button.setFocus()
    QTest.keyClick(button, Key.Key_Space)
    assert pane.global_range_progress is not None
    pane.cancel_global_range()


def test_the_display_flyout_changes_the_colours(win: ViewerWindow):
    pane = win.vm.pane
    _click(win.rail.buttons["display"])
    combo = win.cmap_control.findChild(QtWidgets.QComboBox)
    assert combo is not None
    _click(combo)  # opens the list
    names = combo.view()
    assert _wait_for(names.isVisible)
    for _ in range(combo.findText("magma") - combo.currentIndex()):
        QTest.keyClick(names, Key.Key_Down)
    QTest.keyClick(names, Key.Key_Return)
    assert _wait_for(lambda: pane.colormap == "magma")
    row, col = _brightest(win)
    shown = _drawn(win)[row][col]
    assert (shown.red(), shown.green(), shown.blue()) == pytest.approx((252, 253, 191), abs=3)  # the top of magma
    data = need(pane.image).data
    _click_switch(win.log_switch)
    assert pane.log_display
    np.testing.assert_allclose(need(pane.image).data, np.log1p(np.maximum(data, 0)), rtol=1e-5)
    _click_switch(win.log_switch)
    assert not pane.log_display
    np.testing.assert_allclose(need(pane.image).data, data)


# ---- profiles and animation ------------------------------------------------------------------------------------
def test_the_speed_box_has_the_limits_of_the_view_model(win: ViewerWindow):
    pane, box = win.vm.pane, win.fps_spin
    pane.set_fps(box.maximum() + 1000)
    assert pane.fps == box.maximum()
    pane.set_fps(box.minimum() - 1000)
    assert pane.fps == box.minimum()


def test_the_settings_flyout_changes_the_profiles_and_the_animation(win: ViewerWindow):
    pane = win.vm.pane
    _click(win.rail.buttons["settings"])
    _type(win.fps_spin, "12")
    assert pane.fps == 12
    _click_button(win.play_mode_control, "Bounce")
    assert pane.play_mode is PlayMode.BOUNCE
    for switch, plot, shown in (
        (win.tof_profile_switch, win.pane.tof_dock, lambda: pane.show_tof_profile),
        (win.line_profile_switch, win.pane.line_dock, lambda: pane.show_line_profile),
    ):
        _click_switch(switch)
        assert not shown() and not plot.isVisible()
        _click_switch(switch)
        assert shown() and plot.isVisible()


def test_the_line_profile_controls_change_what_it_reads(win: ViewerWindow):
    pane, data = win.vm.pane, need(win.vm.pane.image).data
    row, col = _brightest(win)
    _click(win.pane.glw.viewport(), _at_pixel(win, row, col))  # the profile reads through here
    for mode, line in ((LineMode.COLUMN, data[:, col]), (LineMode.ROW, data[row, :])):
        _click_button(win.pane.line_mode_control, mode.name.capitalize())
        assert pane.line_mode is mode
        np.testing.assert_allclose(need(pane.line_profile).y, line, rtol=1e-5)
    _click_switch(win.pane.overlay_switch)
    sel, source = need(pane._selection), small_demo()
    axial = sel.axial - source.info.axial_range(sel.segment)[0]
    per_bin = [source.get_segment(sel.segment, k)[row, axial, :] for k in source.info.tof_bins]
    np.testing.assert_allclose(need(pane.line_profile).overlay, per_bin, rtol=1e-5)
    _click_switch(win.pane.overlay_switch)
    assert need(pane.line_profile).overlay == ()
    _click_button(win.pane.line_mode_control, "Free")
    assert pane.line_mode is LineMode.FREE and win.pane.free_roi.isVisible()


def test_clicking_the_image_freezes_the_profile_of_that_line_of_response(win: ViewerWindow):
    pane = win.vm.pane
    row, col = _brightest(win)
    _click(win.pane.glw.viewport(), _at_pixel(win, row, col))
    assert pane.frozen_at is not None
    sel, source = need(pane._selection), small_demo()
    axial = sel.axial - source.info.axial_range(sel.segment)[0]
    counts = [source.get_segment(sel.segment, k)[row, axial, col] for k in source.info.tof_bins]
    np.testing.assert_allclose(need(pane.tof_profile).y, counts)


# ---- opening data ----------------------------------------------------------------------------------------------
def test_the_data_flyout_opens_the_typed_path_and_the_demo(win: ViewerWindow, files: Files):
    data = win.rail.pages["data"]
    for text, press in (("a.npy", None), ("b.npy", "Load")):
        _click(win.rail.buttons["data"])
        files.opened.clear()
        if press is None:
            _type(win.path_edit, text)  # Enter opens it
        else:
            _click(win.path_edit)
            win.path_edit.selectAll()
            QTest.keyClicks(win.path_edit, text)
            _click_button(data, press)
        assert files.opened == [text]
        win.rail.open(None)
    _click(win.rail.buttons["data"])
    files.opened.clear()
    _click_button(data, "Load demo data")
    assert files.opened == ["demo"]


def test_the_window_names_the_file_types_it_opens(empty_win: ViewerWindow, monkeypatch):
    asked: list[str] = []
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *args: (asked.append(args[-1]), ("", ""))[1])
    _click_button(empty_win.empty, "Open file...")
    assert asked == ["Projection data (*.hs *.npy *.npz);;All files (*)"]
    assert empty_win.path_edit.placeholderText() == PATH_PLACEHOLDER
    assert EMPTY_PAGE_HINT in [label.text() for label in empty_win.empty.findChildren(QtWidgets.QLabel)]


@pytest.mark.parametrize("control", ["Browse...", "File > Open", "empty page"])
def test_the_file_dialog_opens_the_chosen_file(empty_win: ViewerWindow, files: Files, monkeypatch, control):
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName", lambda *_args: ("chosen.npy", ""))
    if control == "Browse...":
        _click(empty_win.rail.buttons["data"])
        _click_button(empty_win.rail.pages["data"], "Browse...")
    elif control == "File > Open":
        _choose_from_menu(empty_win, "&File", "&Open...")
    else:
        _click_button(empty_win.empty, "Open file...")
    assert files.opened == ["chosen.npy"] and empty_win.vm.loaded


def test_the_file_menu_opens_the_demo(empty_win: ViewerWindow, files: Files):
    _choose_from_menu(empty_win, "&File", "&Demo data (synthetic TOF)")
    assert files.opened == ["demo"] and empty_win.vm.loaded


def test_the_file_menu_saves_the_image(win: ViewerWindow, tmp_path, monkeypatch):
    target = tmp_path / "slice.png"
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *_args: (str(target), ""))
    _choose_from_menu(win, "&File", "&Save image...")
    assert not QtGui.QImage(str(target)).isNull(), win.vm.error


def test_the_empty_page_opens_the_demo(empty_win: ViewerWindow, files: Files):
    _click_button(empty_win.empty, "Load demo data")
    assert files.opened == ["demo"] and empty_win.vm.loaded
