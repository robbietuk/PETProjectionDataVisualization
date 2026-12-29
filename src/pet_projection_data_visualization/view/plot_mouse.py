# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the plot widgets, and which mouse actions change the range of a plot. The wheel alone never does: it
scrolls the column that the plots are in. When it also zoomed, the plot that slid under the mouse was squashed."""

from __future__ import annotations

import weakref

import pyqtgraph as pg
from PySide6 import QtCore, QtGui

from ._compat import override


def ctrl_held(event: QtGui.QWheelEvent | pg.MouseDragEvent) -> bool:
    """Whether Ctrl (Cmd on a Mac) is held, which makes the wheel or a drag change the range of a plot."""
    return bool(event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)


class ProfilePlot(pg.PlotWidget):
    """A plot that zooms with Ctrl and the wheel, and otherwise leaves the wheel to what scrolls around it."""

    @override
    def wheelEvent(self, ev: QtGui.QWheelEvent) -> None:
        if ctrl_held(ev):
            super().wheelEvent(ev)
        else:
            ev.ignore()  # Qt then offers it to the parent


class ImageArea(pg.GraphicsLayoutWidget):
    """The image and its colour bar; ``pressed`` announces a mouse press before the plot handles it.

    Not an event filter on the viewport: asking Qt for ``viewport()`` while the window is torn down
    crashed at exit with PySide6 6.12 on Python 3.11."""

    pressed = QtCore.Signal()
    moved = QtCore.Signal(QtCore.QPointF)  # every mouse move, at its place on the screen, before the plot handles it
    left = QtCore.Signal()  # the mouse left the widget, which no mouse move announces

    @override
    def mousePressEvent(self, ev: QtGui.QMouseEvent) -> None:
        self.pressed.emit()
        super().mousePressEvent(ev)

    @override
    def mouseMoveEvent(self, ev: QtGui.QMouseEvent) -> None:
        self.moved.emit(ev.globalPosition())
        super().mouseMoveEvent(ev)

    @override
    def leaveEvent(self, ev: QtCore.QEvent) -> None:
        super().leaveEvent(ev)
        self.left.emit()

    @override
    def wheelEvent(self, ev: QtGui.QWheelEvent) -> None:
        if ctrl_held(ev):  # zooms the axis of the colour bar
            super().wheelEvent(ev)
        else:
            ev.ignore()


def drag_axis_with_ctrl_only(hist: pg.HistogramLUTItem) -> None:
    """A drag beside the level handles of the colour bar slides its axis only while Ctrl is held: a drag that just
    missed a handle moved the colours away from their numbers."""
    box = weakref.ref(hist.vb)  # not the box itself, which would then keep itself alive

    def drag(ev: pg.MouseDragEvent, axis: int | None = None) -> None:
        vb = box()
        if vb is not None and ctrl_held(ev):
            pg.ViewBox.mouseDragEvent(vb, ev, axis)
        else:
            ev.ignore()

    hist.vb.mouseDragEvent = drag
