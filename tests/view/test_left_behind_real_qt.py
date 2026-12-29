# SPDX-License-Identifier: Apache-2.0
"""What moves over the image (profile line, free line) leaves no old pixels on the screen, in real PySide6 + pyqtgraph."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LineMode, ViewerViewModel


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    w.resize(1320, 840)  # wide enough to dock the plot column: with it folded away the old pixels went away
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _on_screen(win: ViewerWindow) -> np.ndarray:
    """The pixels the window shows now. Not ``win.grab()``, which paints everything anew."""
    shot = win.screen().grabWindow(win.winId()).toImage().convertToFormat(QtGui.QImage.Format.Format_RGB32)
    pixels = np.frombuffer(shot.constBits(), np.uint8).reshape(shot.height(), shot.width(), 4)
    return pixels[..., :3].astype(int)


def _left_behind(win: ViewerWindow) -> int:
    """How many pixels of the image area change when all of it is painted anew."""
    area = win.pane.glw
    at = area.mapTo(win, QtCore.QPoint(0, 0))
    x, y, width, height = at.x(), at.y(), area.width(), area.height()
    QTest.qWait(50)
    before = _on_screen(win)[y : y + height, x : x + width]
    area.viewport().update()
    QTest.qWait(50)
    after = _on_screen(win)[y : y + height, x : x + width]
    return int((abs(before - after).max(axis=2) > 8).sum())


@pytest.mark.parametrize("mode", [LineMode.ROW, LineMode.COLUMN])
def test_the_profile_line_leaves_nothing_behind_when_the_mouse_moves_on(win: ViewerWindow, mode: LineMode):
    vm = win.vm.pane
    vm.set_line_mode(mode)
    image = need(vm.image)
    for part in np.linspace(0.1, 0.9, 9):
        vm.hover_at(image.x0 + image.width * part, image.y0 + image.height * part)
        QTest.qWait(20)
    assert win.pane.line_path.isVisible()
    assert _left_behind(win) == 0


@pytest.mark.parametrize("along", [0.0, 0.5], ids=["its end", "its middle"])
def test_a_dragged_free_line_leaves_nothing_behind(win: ViewerWindow, along: float):
    """Dragged with the mouse, by a handle or as a whole."""
    win.vm.pane.set_line_mode(LineMode.FREE)
    before = x0, y0, x1, y1 = need(win.vm.pane.free_line)
    port, left = win.pane.glw.viewport(), QtCore.Qt.MouseButton.LeftButton
    grip = QtCore.QPointF(x0 + (x1 - x0) * along, y0 + (y1 - y0) * along)
    start = win.pane.glw.mapFromScene(win.pane.plot.vb.mapViewToScene(grip))
    QTest.mouseMove(port, start)
    QTest.qWait(20)
    QTest.mousePress(port, left, pos=start)
    for step in range(1, 11):
        at = QtCore.QPointF(start + QtCore.QPoint(6, 14) * step)
        none, plain = QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier
        move = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, at, port.mapToGlobal(at), none, left, plain)
        QtWidgets.QApplication.sendEvent(port, move)
        QTest.qWait(20)  # pyqtgraph drops moves that follow too soon
    left_behind = _left_behind(win)
    QTest.mouseRelease(port, left, pos=start + QtCore.QPoint(60, 140))
    assert win.vm.pane.free_line != before
    assert left_behind == 0
