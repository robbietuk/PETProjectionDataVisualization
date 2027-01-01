# SPDX-License-Identifier: Apache-2.0
"""The mouse wheel over the plots, and the hints that show under a resting mouse (PySide6, offscreen; #512, #515),
and the cross of frozen profiles (#514)."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import small_demo
from helpers import as_is
from pet_projection_data_visualization.view.label_text import HINT_WIDTH, hint
from pet_projection_data_visualization.view.own_plot import OwnPlot
from pet_projection_data_visualization.view.theme import DARK, LIGHT
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LevelMode, TofDisplay, ViewerViewModel

pytestmark = pytest.mark.skipif(
    QtCore.QLibraryInfo.version() < QtCore.QVersionNumber(6, 8), reason="QTest.wheelEvent came with 6.8"
)
NONE, CTRL = QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.ControlModifier


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    w = ViewerWindow(ViewerViewModel(as_is))
    w.resize(1320, 640)  # low: the plots do not all fit in their column
    w.show()
    assert w.vm.load(small_demo())
    w.vm.pane.hover_at(0, 3)
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _wheel(plot: pg.GraphicsView, box: QtWidgets.QGraphicsWidget, modifiers: QtCore.Qt.KeyboardModifier = NONE) -> None:
    """One notch away from the user in the middle of ``box``, sent to the window like a real one: Qt offers it to the
    widgets around the plot too."""
    window = plot.window()
    middle = plot.mapFromScene(box.sceneBoundingRect().center())
    at = QtCore.QPointF(plot.viewport().mapTo(window, middle))
    QtTest.QTest.wheelEvent(window.windowHandle(), at, QtCore.QPoint(0, 120), stateKey=modifiers)
    QtWidgets.QApplication.processEvents()


def _ranges(box: pg.ViewBox) -> list[float]:
    box.updateAutoRange()
    return [end for axis in box.viewRange() for end in axis]


def _plot_ranges(plot: OwnPlot) -> list[float]:
    return [end for axis in plot.view_range() for end in axis]


def _wheel_on_plot(plot: OwnPlot, modifiers: QtCore.Qt.KeyboardModifier = NONE) -> None:
    """One notch away from the user in the middle of the curves, sent to the window like a real one."""
    window = plot.window()
    at = QtCore.QPointF(plot.mapTo(window, plot.curve_area().center().toPoint()))
    QtTest.QTest.wheelEvent(window.windowHandle(), at, QtCore.QPoint(0, 120), stateKey=modifiers)
    QtWidgets.QApplication.processEvents()


def _scroll_to(win: ViewerWindow, plot: QtWidgets.QWidget) -> QtWidgets.QScrollBar:
    """Bring ``plot`` into view; the scroll bar of its column, which can then go back up."""
    area = win.pane.plot_column.findChild(QtWidgets.QScrollArea)
    assert isinstance(area, QtWidgets.QScrollArea)
    bar, port = area.verticalScrollBar(), area.viewport()
    bar.setValue(bar.value() + plot.mapTo(port, plot.rect().center()).y() - port.rect().center().y())
    QtWidgets.QApplication.processEvents()
    assert bar.value() > 0
    return bar


@pytest.mark.parametrize("tof", [True, False])
def test_the_wheel_over_a_profile_plot_scrolls_the_column(win: ViewerWindow, tof: bool):
    plot = win.pane.tof_plot if tof else win.pane.line_plot
    bar = _scroll_to(win, plot)
    start = bar.value()
    before = _plot_ranges(plot)
    _wheel_on_plot(plot)
    assert bar.value() < start
    assert _plot_ranges(plot) == pytest.approx(before)
    assert any(plot.fits())  # the next profile is fitted too


@pytest.mark.parametrize("tof", [True, False])
def test_ctrl_and_the_wheel_zoom_a_profile_plot(win: ViewerWindow, tof: bool):
    plot = win.pane.tof_plot if tof else win.pane.line_plot
    bar = _scroll_to(win, plot)
    start = bar.value()
    before = _plot_ranges(plot)
    _wheel_on_plot(plot, CTRL)
    assert _plot_ranges(plot) != pytest.approx(before) and bar.value() == start


def test_the_wheel_over_the_colour_bar_zooms_its_axis_only_with_ctrl(win: ViewerWindow):
    pane = win.pane
    before = pane.hist.getHistogramRange()
    _wheel(pane.glw, pane.hist)
    assert pane.hist.getHistogramRange() == pytest.approx(before)
    _wheel(pane.glw, pane.hist, CTRL)
    lo, hi = pane.hist.getHistogramRange()
    assert before[0] < lo < hi < before[1]  # away from the user: closer


@pytest.mark.parametrize("modifiers", [NONE, CTRL])
def test_a_drag_beside_the_levels_moves_the_axis_of_the_colour_bar_only_with_ctrl(
    win: ViewerWindow, monkeypatch: pytest.MonkeyPatch, modifiers: QtCore.Qt.KeyboardModifier
):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", -1)  # else pyqtgraph drops moves that come quickly
    pane, left = win.pane, QtCore.Qt.MouseButton.LeftButton
    win.vm.pane.set_manual_levels(2.0, 4.0)
    pane.hist.setHistogramRange(0.0, 20.0)
    QtWidgets.QApplication.processEvents()
    before, port = pane.hist.getHistogramRange(), pane.glw.viewport()
    start = pane.glw.mapFromScene(pane.hist.mapToScene(pane.hist.place_of(15.0)))
    QtTest.QTest.mouseMove(port, start)
    QtTest.QTest.mousePress(port, left, modifiers, start)
    for step in range(1, 7):
        at = QtCore.QPointF(start + QtCore.QPoint(0, 10 * step))
        kind, no_button = QtCore.QEvent.Type.MouseMove, QtCore.Qt.MouseButton.NoButton
        move = QtGui.QMouseEvent(kind, at, port.mapToGlobal(at), no_button, left, modifiers)
        QtWidgets.QApplication.sendEvent(port, move)
    QtTest.QTest.mouseRelease(port, left, modifiers, start + QtCore.QPoint(0, 60))
    QtWidgets.QApplication.processEvents()
    after = pane.hist.getHistogramRange()
    if modifiers == NONE:
        assert after == before
    else:  # the numbers went down with the mouse: the axis now shows higher levels, over the same length
        assert after[0] > before[0] and after[1] - after[0] == pytest.approx(before[1] - before[0])
    assert win.vm.pane.levels == (2.0, 4.0) and win.vm.pane.level_mode is LevelMode.LOCKED


# ---- hints ----
def test_a_rail_button_with_a_summary_has_no_tooltip_over_it(win: ViewerWindow):
    for key, button in win.rail.buttons.items():
        win.rail.show_peek(key)
        assert win.rail.peeking == key and win.rail.peek.text()
        assert button.toolTip() == "" and button.accessibleDescription()


def test_no_hint_is_one_very_long_line(win: ViewerWindow):
    win.vm.pane.set_tof_mode(TofDisplay.SUM)  # the play button now says why it cannot play
    tips = {w.toolTip() for w in win.findChildren(QtWidgets.QWidget) if w.toolTip()}
    assert any("\n" in tip for tip in tips)
    lines = {line for tip in tips for line in tip.split("\n") if " " in line}  # a web address can't be broken
    assert [line for line in lines if len(line) > HINT_WIDTH] == []


def test_a_hint_keeps_its_own_lines_and_words():
    text = "one two three " * 12 + "\nDrag: rotate."
    lines = hint(text).split("\n")
    assert max(map(len, lines)) <= HINT_WIDTH and lines[-1] == "Drag: rotate."
    assert " ".join(lines).split() == text.split()
    assert hint("short") == "short"


# ---- frozen profiles ----
def test_the_cross_is_an_outline_while_the_frozen_lor_is_in_another_slice(
    win: ViewerWindow, app: QtWidgets.QApplication
):
    vm, marker = win.vm.pane, win.pane.freeze_marker

    def colours() -> tuple[str, str]:
        app.processEvents()
        assert len(marker.points()) == 1
        return marker.opts["brush"].color().name(), marker.opts["pen"].color().name()

    win.pane.set_palette(LIGHT)
    cross, outline = (LIGHT.marker.lower(), LIGHT.halo.lower()), (LIGHT.halo.lower(), LIGHT.marker.lower())
    vm.set_value("axial", 3)
    vm.click_at(-3.0, 4.0)
    assert colours() == cross
    vm.set_value("axial", 4)
    assert colours() == outline
    win.pane.set_palette(DARK)  # a new theme keeps it
    assert colours() == (DARK.halo.lower(), DARK.marker.lower())
    win.pane.set_palette(LIGHT)
    vm.set_value("axial", 3)
    assert colours() == cross
