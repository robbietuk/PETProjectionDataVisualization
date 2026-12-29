# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: a plot of curves that is drawn in one paint, straight from its numbers.

It replaces pyqtgraph's ``PlotWidget`` for the two profile plots. pyqtgraph keeps an item for every axis,
curve, line and label, each with its own Python code for bounds, ranges and painting, and works the ticks of an
axis out again in Python whenever a range moves: about 4 ms for one plot with a new curve, 1.8 ms here
(docs/UPDATE_SPEED.md, "Third round"). The numbers come from ``viewmodel/plot_frame.py``.

The mouse: Ctrl and the wheel zoom around the cursor, a drag moves the curves, a double click or the *A* button
fits them again. Without Ctrl the wheel is left to what scrolls around the plot.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt
from pyqtgraph.Qt.internals import PrimitiveArray
from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import plot_frame as frame
from ._compat import override
from .plot_mouse import ctrl_held
from .styling import keep_paints_all_of_itself
from .theme import FONT_SIZE

Curve = tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]
_NO_CURVE: Curve = (np.empty(0), np.empty(0))
_TICK, _SMALL_TICK, _GAP = 6, 3, 4
_X_PER_LABEL, _Y_PER_LABEL = 56, 34  # pixels for one numbered tick
_SYMBOL = 3.5  # radius of the dot of a value


class OwnPlot(QtWidgets.QWidget):
    """Curves over two axes. ``fixed_x`` makes the horizontal axis one that only ``set_x_range`` moves (the TOF
    bins); ``symbols`` draws a dot at every value of the main curve."""

    def __init__(
        self, *, fixed_x: bool = False, symbols: bool = False, parent: QtWidgets.QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)  # paints all of itself
        self._fixed_x, self._symbols = fixed_x, symbols
        self._curve: Curve = _NO_CURVE
        self._overlay: tuple[Curve, ...] = ()
        self._labels = ("", "")  # bottom, left
        self._view: tuple[frame.Range, frame.Range] = ((0.0, 1.0), (0.0, 1.0))
        self._auto = [not fixed_x, True]
        self._floor: float | None = None
        self._marker: float | None = None
        self._reference: float | None = None
        self._reference_fits = False
        self._drag: QtCore.QPointF | None = None
        self._lines = PrimitiveArray(QtCore.QLineF, 4)
        self._colours = {name: QtGui.QColor("black") for name in ("surface", "axis", "curve", "overlay", "marker")}
        self._fit_button = QtWidgets.QToolButton(self)
        self._fit_button.setText("A")
        self._fit_button.setToolTip("Fit the plot to the curve again")
        self._fit_button.setAccessibleName("Fit the plot to the curve")
        self._fit_button.setAutoRaise(True)
        self._fit_button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self._fit_button.setVisible(False)
        self._fit_button.clicked.connect(self.fit)

    # ---- what is shown -------------------------------------------------------------------------------
    @property
    def curve(self) -> Curve:
        return self._curve

    @property
    def overlay(self) -> tuple[Curve, ...]:
        return self._overlay

    @property
    def labels(self) -> tuple[str, str]:
        """The names of the bottom and the left axis."""
        return self._labels

    @property
    def marker(self) -> float | None:
        return self._marker

    @property
    def reference(self) -> float | None:
        return self._reference

    @property
    def fit_button(self) -> QtWidgets.QToolButton:
        return self._fit_button

    def view_range(self) -> tuple[frame.Range, frame.Range]:
        """What the axes show: (left, right) and (bottom, top)."""
        self._settle()
        return self._view

    def curve_area(self) -> QtCore.QRectF:
        """Where the curves are drawn, inside the axes."""
        box = self._settle()
        return QtCore.QRectF(box.left, box.top, box.width, box.height)

    def place_of(self, x: float, y: float) -> QtCore.QPointF:
        """Where the value ``(x, y)`` is drawn in the widget."""
        box = self._settle()
        across, up = self._view
        return QtCore.QPointF(
            frame.pixel_of(x, across, box.left, box.width), frame.pixel_of(y, up, box.top, box.height, upwards=True)
        )

    def fits(self) -> tuple[bool, bool]:
        """Whether the horizontal and the vertical axis follow the curves by themselves."""
        return self._auto[0], self._auto[1]

    def set_curves(self, x: Sequence[float], y: Sequence[float], overlay: Sequence[Sequence[float]] = ()) -> None:
        """The main curve, and curves under it over the same ``x``."""
        if len(x) == 0 and self._curve[0].size == 0 and not self._overlay:
            return  # still nothing to show, as on every step without a profile
        xs = np.asarray(x, dtype=np.float64)
        self._curve = (xs, np.asarray(y, dtype=np.float64))
        self._overlay = tuple((xs, np.asarray(one, dtype=np.float64)) for one in overlay)
        self.update()

    def set_labels(self, bottom: str, left: str) -> None:
        if (bottom, left) != self._labels:
            self._labels = (bottom, left)
            self.update()

    def set_colours(self, **colours: str | QtGui.QColor) -> None:
        """``surface``, ``axis``, ``curve``, ``overlay`` and ``marker``."""
        for name, colour in colours.items():
            self._colours[name] = QtGui.QColor(colour)
        self.update()

    def colour(self, name: str) -> QtGui.QColor:
        return self._colours[name]

    def set_marker(self, at: float | None) -> None:
        """An upright line at ``at`` on the horizontal axis."""
        if at != self._marker:
            self._marker = at
            self.update()

    def set_reference(self, value: float | None, fits: bool = False) -> None:
        """A dashed level line. With ``fits``, a fitted axis makes room for it."""
        if (value, fits) != (self._reference, self._reference_fits):
            self._reference, self._reference_fits = value, fits
            self.update()

    def set_x_range(self, lo: float, hi: float) -> None:
        self._view = ((lo, hi), self._view[1])
        self.update()

    def set_floor(self, floor: float | None) -> None:
        """Keep the vertical axis from being moved below ``floor`` (None: no limit)."""
        self._floor = floor

    @property
    def floor(self) -> float | None:
        return self._floor

    def fit(self) -> None:
        """Have the axes follow the curves again."""
        self._auto = [not self._fixed_x, True]
        self._fit_button.setVisible(False)
        self.update()

    # ---- geometry ------------------------------------------------------------------------------------
    def _box(self) -> frame.Box:
        metrics = self.fontMetrics()
        line = metrics.height()
        left = line + _GAP + metrics.horizontalAdvance("0000") + _GAP + _TICK
        bottom = _TICK + _GAP + line + (line + _GAP if self._labels[0] else 0)
        return frame.Box(left, 6, max(self.width() - left - 8, 1), max(self.height() - 6 - bottom, 1))

    def _settle(self) -> frame.Box:
        """Fit the axes that follow the curves, and say where the curves are drawn."""
        box = self._box()
        across, up = self._view
        if self._auto[0]:
            ends = frame.bounds([self._curve[0]])
            across = frame.fitted(*ends, box.width) if ends is not None else across
        if self._auto[1]:
            values = [self._curve[1], *(y for _, y in self._overlay)]
            if self._reference is not None and self._reference_fits:
                values.append(np.array([self._reference]))
            ends = frame.bounds(values)
            up = frame.held(frame.fitted(*ends, box.height), self._floor) if ends is not None else up
        self._view = (across, up)
        return box

    # ---- painting ------------------------------------------------------------------------------------
    @override
    def event(self, event: QtCore.QEvent) -> bool:
        done = super().event(event)
        keep_paints_all_of_itself(self, event)
        return done

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        box = self._settle()
        across, up = self._view
        painter = QtGui.QPainter(self)
        try:
            painter.fillRect(self.rect(), self._colours["surface"])
            self._paint_axes(painter, box, across, up)
            painter.setClipRect(QtCore.QRectF(box.left, box.top, box.width, box.height))
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            for x, y in self._overlay:
                self._paint_curve(painter, x, y, across, up, box, self._colours["overlay"], 1.0)
            self._paint_curve(painter, *self._curve, across, up, box, self._colours["curve"], 2.0)
            if self._symbols:
                self._paint_symbols(painter, across, up, box)
            self._paint_guides(painter, across, up, box)
        finally:
            painter.end()

    def _paint_axes(self, painter: QtGui.QPainter, box: frame.Box, across: frame.Range, up: frame.Range) -> None:
        flags = QtCore.Qt.AlignmentFlag
        painter.setPen(QtGui.QPen(self._colours["axis"], 1))
        base, right = box.top + box.height, box.left + box.width
        painter.drawLine(QtCore.QLineF(box.left, box.top, box.left, base))
        painter.drawLine(QtCore.QLineF(box.left, base, right, base))
        line = self.fontMetrics().height()
        bottom_axis = frame.axis(across, box.width, _X_PER_LABEL)
        for tick in bottom_axis.ticks:
            x = round(frame.pixel_of(tick.value, across, box.left, box.width))
            painter.drawLine(x, round(base), x, round(base) + (_TICK if tick.text else _SMALL_TICK))
            if tick.text:
                place = QtCore.QRectF(x - 40, base + _TICK + _GAP - 2, 80, line)
                painter.drawText(place, int(flags.AlignHCenter | flags.AlignTop), tick.text)
        left_axis = frame.axis(up, box.height, _Y_PER_LABEL)
        for tick in left_axis.ticks:
            y = round(frame.pixel_of(tick.value, up, box.top, box.height, upwards=True))
            painter.drawLine(round(box.left) - (_TICK if tick.text else _SMALL_TICK), y, round(box.left), y)
            if tick.text:
                place = QtCore.QRectF(0, y - line / 2, box.left - _TICK - _GAP, line)
                painter.drawText(place, int(flags.AlignRight | flags.AlignVCenter), tick.text)
        bottom, left = (
            f"{name} ({axis.scale})" if axis.scale else name
            for name, axis in zip(self._labels, (bottom_axis, left_axis), strict=True)
        )
        if bottom:
            place = QtCore.QRectF(box.left, self.height() - line - 2, box.width, line)
            painter.drawText(place, int(flags.AlignHCenter | flags.AlignVCenter), bottom)
        if left:
            painter.save()
            painter.translate(2, base)
            painter.rotate(-90)
            painter.drawText(QtCore.QRectF(0, 0, box.height, line), int(flags.AlignHCenter | flags.AlignVCenter), left)
            painter.restore()

    def _paint_curve(
        self,
        painter: QtGui.QPainter,
        x: npt.NDArray[np.float64],
        y: npt.NDArray[np.float64],
        across: frame.Range,
        up: frame.Range,
        box: frame.Box,
        colour: QtGui.QColor,
        width: float,
    ) -> None:
        lines = frame.segments(x, y, across, up, box)
        if len(lines) == 0:
            return
        pen = QtGui.QPen(colour, width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)  # single lines, which Qt draws fast, joined without gaps
        painter.setPen(pen)
        self._lines.resize(len(lines))
        self._lines.ndarray()[:] = lines
        painter.drawLines(*self._lines.drawargs())

    def _paint_symbols(self, painter: QtGui.QPainter, across: frame.Range, up: frame.Range, box: frame.Box) -> None:
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(self._colours["curve"])
        px, py = frame.pixels_of(*self._curve, across, up, box)
        for x, y in zip(px.tolist(), py.tolist(), strict=True):
            if x == x and y == y:  # not NaN
                painter.drawEllipse(QtCore.QPointF(x, y), _SYMBOL, _SYMBOL)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    def _paint_guides(self, painter: QtGui.QPainter, across: frame.Range, up: frame.Range, box: frame.Box) -> None:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        if self._marker is not None:
            x = frame.pixel_of(self._marker, across, box.left, box.width)
            painter.setPen(QtGui.QPen(self._colours["marker"], 2))
            painter.drawLine(QtCore.QLineF(x, box.top, x, box.top + box.height))
        if self._reference is not None:
            y = frame.pixel_of(self._reference, up, box.top, box.height, upwards=True)
            painter.setPen(QtGui.QPen(self._colours["marker"], 2, QtCore.Qt.PenStyle.DashLine))
            painter.drawLine(QtCore.QLineF(box.left, y, box.left + box.width, y))

    # ---- the mouse -----------------------------------------------------------------------------------
    def zoom_to(self, across: frame.Range | None = None, up: frame.Range | None = None) -> None:
        """Show these ranges, as a user who zoomed to them: that axis no longer follows the curves."""
        if across is not None and not self._fixed_x:
            self._view = (across, self._view[1])
            self._auto[0] = False
        if up is not None:
            self._view = (self._view[0], frame.held(up, self._floor))
            self._auto[1] = False
        self._fit_button.setVisible(not self._auto[1] or not (self._fixed_x or self._auto[0]))
        self.update()

    def zoom(self, notches: float, at: QtCore.QPointF) -> None:
        """Zoom around the place ``at`` in the widget, as Ctrl and the wheel do."""
        box = self._settle()
        across, up = self._view
        x = frame.value_at(at.x(), across, box.left, box.width)
        y = frame.value_at(at.y(), up, box.top, box.height, upwards=True)
        self.zoom_to(frame.zoomed(across, x, notches), frame.zoomed(up, y, notches, self._floor))

    def pan(self, dx: float, dy: float) -> None:
        """Move the curves by ``dx``, ``dy`` pixels, as a drag does."""
        box = self._settle()
        across, up = self._view
        by_x = -dx * (across[1] - across[0]) / box.width
        by_y = dy * (up[1] - up[0]) / box.height
        self.zoom_to(frame.panned(across, by_x), frame.panned(up, by_y, self._floor))

    @override
    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        if not ctrl_held(event):
            event.ignore()  # Qt then offers it to the parent
            return
        self.zoom(event.angleDelta().y() / 120.0, event.position())
        event.accept()

    @override
    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag = event.position()
        super().mousePressEvent(event)

    @override
    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag is not None and event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            step = event.position() - self._drag
            self._drag = event.position()
            self.pan(step.x(), step.y())
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        self._drag = None
        super().mouseReleaseEvent(event)

    @override
    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag = None
            self.fit()
            event.accept()

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        side = self.fontMetrics().height() + 4
        self._fit_button.setGeometry(2, self.height() - side - 2, side, side)

    @override
    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(320, 12 * FONT_SIZE)
