# SPDX-License-Identifier: Apache-2.0
"""Controls under an open flyout or the popped-out profile plots: Tab skips them. Real PySide6 + pyqtgraph, offscreen."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from helpers import need
from pet_projection_data_visualization.sources import make_demo_source
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel

DIRECTIONS = (QtCore.Qt.Key.Key_Tab, QtCore.Qt.Key.Key_Backtab)


@pytest.fixture
def app() -> QtWidgets.QApplication:
    running = QtWidgets.QApplication.instance()
    return running if isinstance(running, QtWidgets.QApplication) else QtWidgets.QApplication([])


@pytest.fixture
def window(app: QtWidgets.QApplication) -> Iterator[ViewerWindow]:
    """Narrow: the profile plots are folded."""
    window = ViewerWindow(ViewerViewModel(lambda _source: make_demo_source()))
    window.vm.load("demo")
    window.show()
    window.activateWindow()
    _resize(window, 780, 700)
    assert window.pane.plot_panel.folded
    yield window
    window.close()
    window.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _resize(window: ViewerWindow, width: int, height: int) -> None:
    window.resize(width, height)
    for _ in range(6):
        QtWidgets.QApplication.processEvents()


def _tab_stops(window: ViewerWindow, key: QtCore.Qt.Key = QtCore.Qt.Key.Key_Tab) -> list[QtWidgets.QWidget]:
    """What Tab (or Shift+Tab) reaches, in its order."""
    stops: list[QtWidgets.QWidget] = []
    window.pages.setFocus()
    while True:
        QtTest.QTest.keyClick(need(window.focusWidget()), key)
        stop = need(window.focusWidget())
        if stop in stops:
            return stops
        stops.append(stop)


def _level_controls(window: ViewerWindow) -> set[QtWidgets.QWidget]:
    panel = window.pane.level_panel
    return {stop for stop in _tab_stops(window) if panel.isAncestorOf(stop)}


def _middle(widget: QtWidgets.QWidget) -> QtCore.QPoint:
    return widget.mapToGlobal(widget.rect().center())


def _under(overlay: QtWidgets.QWidget, stops: list[QtWidgets.QWidget]) -> list[str]:
    area = QtCore.QRect(overlay.mapToGlobal(QtCore.QPoint(0, 0)), overlay.size())
    return [s.accessibleName() for s in stops if not overlay.isAncestorOf(s) and area.contains(_middle(s))]


@pytest.mark.parametrize("key", DIRECTIONS)
def test_tab_skips_the_level_controls_under_the_popped_out_profiles(window: ViewerWindow, key: QtCore.Qt.Key):
    levels = _level_controls(window)
    before = _tab_stops(window, key)
    assert {window.level_edits["low"], window.level_edits["high"]} < levels and len(levels) == 4
    panel = window.pane.plot_panel
    panel.set_open(True)
    out = _tab_stops(window, key)
    assert not _under(window.pane.plot_column, out)
    column = window.pane.plot_column
    covered = [s for s in before if s in levels and s not in out]
    assert covered and {s.accessibleName() for s in covered} == set(_under(column, before))
    # the scanner view, which was beside the image, is on the pop-out now
    assert [s for s in out if not column.isAncestorOf(s)] == [
        s for s in before if s not in covered and not column.isAncestorOf(s)
    ]
    assert panel.popped_out  # it stays while the rest of the window is used
    assert any(window.pane.plot_column.isAncestorOf(s) for s in out)
    panel.set_open(False)
    assert _tab_stops(window, key) == before


@pytest.mark.parametrize("key", DIRECTIONS)
def test_tab_skips_the_controls_under_a_flyout(window: ViewerWindow, key: QtCore.Qt.Key):
    before = _tab_stops(window, key)
    assert window.dim_controls["segment"]._spin in before
    window.rail.open("settings")
    QtWidgets.QApplication.processEvents()
    assert _under(window.rail.flyouts, before)
    out = _tab_stops(window, key)
    assert window.rail.open_flyout == "settings" and not _under(window.rail.flyouts, out)
    assert window.theme_switch in out and window.dim_controls["segment"]._slider in out  # mostly beside the flyout
    window.rail.open(None)
    assert _tab_stops(window, key) == before


def test_tab_reaches_what_lies_on_top_when_the_flyout_and_the_profiles_overlap(window: ViewerWindow):
    window.pane.plot_panel.set_open(True)
    window.rail.open("settings")
    QtWidgets.QApplication.processEvents()
    out = _tab_stops(window)
    assert not _under(window.rail.flyouts, out)
    assert any(window.rail.flyouts.isAncestorOf(s) for s in out)
    assert any(window.pane.plot_column.isAncestorOf(s) for s in out)


def test_docked_profiles_leave_every_control_in_the_tab_order(window: ViewerWindow):
    levels = _level_controls(window)
    window.pane.plot_panel.set_open(True)
    _resize(window, 1320, 840)
    assert not window.pane.plot_panel.folded and _level_controls(window) == levels


def test_space_does_not_press_a_button_that_the_profiles_just_covered(window: ViewerWindow):
    button = next(b for b in _level_controls(window) if type(b) is QtWidgets.QPushButton)
    button.setFocus()
    clicks: list[bool] = []
    assert isinstance(button, QtWidgets.QPushButton)
    button.clicked.connect(clicks.append)
    QtTest.QTest.mouseClick(window.pane.plot_panel.tab, QtCore.Qt.MouseButton.LeftButton)  # leaves the focus
    assert window.focusWidget() is window.pages
    QtTest.QTest.keyClick(need(window.focusWidget()), QtCore.Qt.Key.Key_Space)
    assert not clicks


def test_opening_a_flyout_with_the_mouse_takes_the_focus_from_a_control_under_it(window: ViewerWindow):
    window.dim_controls["segment"]._spin.setFocus()
    QtTest.QTest.mouseClick(window.rail.buttons["settings"], QtCore.Qt.MouseButton.LeftButton)
    assert window.rail.open_flyout == "settings" and window.focusWidget() is window.pages


@pytest.mark.parametrize("key", DIRECTIONS)
def test_tab_skips_a_control_that_scrolls_under_a_flyout(app: QtWidgets.QApplication, key: QtCore.Qt.Key):
    """Without TOF, the popped-out profiles hold the scanner view and scroll in a short window."""
    window = ViewerWindow(ViewerViewModel(lambda _source: make_demo_source(tof_bins=1)))
    try:
        window.vm.load("demo")
        window.show()
        window.activateWindow()
        for width in (580, 640, 700):
            _resize(window, width, 600)
            window.pane.plot_panel.set_open(True)
            window.rail.open("data")
            app.processEvents()
            window.pages.setFocus()
            for _ in range(60):  # more than once round
                QtTest.QTest.keyClick(need(window.focusWidget()), key)
                reached = need(window.focusWidget())
                assert not _under(window.rail.flyouts, [reached]), (width, reached.accessibleName())
    finally:
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
