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

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import plot_frame as frame
from ._compat import override
from .plot_mouse import ctrl_held
from .styling import keep_paints_all_of_itself

Curve = frame.Curve
_TICK, _SMALL_TICK, _GAP = 6, 3, 4
# much more than there is room for: a splitter gives what is to spare to the others once a plot has what it prefers
_PREFERRED_HEIGHT = 480
_X_PER_LABEL, _Y_PER_LABEL, _WHOLE_PER_LABEL = 34, 22, 24  # pixels for one numbered tick
_SYMBOL = 3.5  # radius of the dot of a value


class OwnPlot(QtWidgets.QWidget):
    """Curves over two axes. ``fixed_x`` makes the horizontal axis one that only ``set_x_range`` moves and that
    counts whole things (the TOF bins); ``symbols`` draws a dot at every value of the main curve."""

    def __init__(
        self,
        *,
        fixed_x: bool = False,
        symbols: bool = False,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)  # paints all of itself
        policy = QtWidgets.QSizePolicy.Policy.Expanding  # takes the room of its card, as the 3D view does
        self.setSizePolicy(policy, policy)
        self._fixed_x, self._symbols = fixed_x, symbols
        self._curve: Curve = frame.NO_CURVE
        self._overlay: tuple[Curve, ...] = ()
        self._labels = ("", "")  # bottom, left
        self._view: tuple[frame.Range, frame.Range] = ((0.0, 1.0), (0.0, 1.0))
        self._auto = [not fixed_x, True]
        self._floor: float | None = None
        self._marker: float | None = None
        self._reference: float | None = None
        self._reference_fits = False
        self._drag: QtCore.QPointF | None = None  # where a button was pressed, or the drag last was
        self._pressed = QtCore.QPointF()  # where the drag began: a drag with the right button zooms around it
        self._button = QtCore.Qt.MouseButton.NoButton  # the button of the drag: left moves, right zooms
        self._dragging = False  # the mouse moved far enough from there to mean a drag and not a click
        self._lines = pg.Qt.internals.PrimitiveArray(QtCore.QLineF, 4)
        self._colours = {name: QtGui.QColor() for name in ("surface", "axis", "curve", "overlay", "marker")}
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
        return QtCore.QPointF(*frame.place(x, y, across, up, box))

    def fits(self) -> tuple[bool, bool]:
        """Whether the horizontal and the vertical axis follow the curves by themselves."""
        return self._auto[0], self._auto[1]

    def set_curves(self, x: Sequence[float], y: Sequence[float], overlay: Sequence[Sequence[float]] = ()) -> None:
        """The main curve, and curves under it over the same ``x``."""
        if len(x) == 0 and self._curve[0].size == 0 and not self._overlay:
            return  # still nothing to show, as on every step without a profile
        self._curve = frame.curve(x, y)
        self._overlay = tuple(frame.curve(x, one) for one in overlay)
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
        if floor != self._floor:
            self._floor = floor
            self._view = (self._view[0], frame.held(self._view[1], floor))
            self.update()

    @property
    def floor(self) -> float | None:
        return self._floor

    def fit(self) -> None:
        """Have the axes follow the curves again."""
        self._auto = [not self._fixed_x, True]
        self._fit_button.setVisible(False)
        self.update()

    # ---- geometry ------------------------------------------------------------------------------------
    def _settle(self) -> frame.Box:
        """Fit the axes that follow the curves, and say where the curves are drawn. The margin on the left is as
        wide as the longest number beside the axis needs, up to nearly half the widget."""
        metrics = self.fontMetrics()
        line = metrics.height()
        bottom = _TICK + _GAP + line + (line + _GAP if self._labels[0] else 0)
        height = max(self.height() - 6 - bottom, 1)
        across, up = self._view
        if self._auto[1]:
            heights = [self._curve[1], *(y for _, y in self._overlay)]
            fitted = frame.following(heights, height, self._reference if self._reference_fits else None)
            up = frame.held(fitted, self._floor) if fitted is not None else up
        texts = ("000", *frame.numbers(up, height, _Y_PER_LABEL))  # room for three digits at least
        numbers = max(metrics.horizontalAdvance(text) for text in texts)
        left = min(line + _GAP + numbers + _GAP + _TICK, self.width() * 9 // 20)
        box = frame.Box(left, 6, max(self.width() - left - 8, 1), height)
        if self._auto[0]:
            across = frame.following([self._curve[0]], box.width) or across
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
            for under in self._overlay:
                self._paint_thin_curve(painter, under, across, up, box, self._colours["overlay"])
            self._paint_curve(painter, self._curve, across, up, box, self._colours["curve"], 2.0)
            if self._symbols:
                self._paint_symbols(painter, across, up, box)
            self._paint_guides(painter, across, up, box)
        finally:
            painter.end()

    def _paint_axes(self, painter: QtGui.QPainter, box: frame.Box, across: frame.Range, up: frame.Range) -> None:
        flags = QtCore.Qt.AlignmentFlag
        loose = QtCore.Qt.TextFlag.TextDontClip  # the text is placed at a point, not in a rectangle
        painter.setPen(QtGui.QPen(self._colours["axis"], 1))
        for edge in frame.frame_lines(box):
            painter.drawLine(QtCore.QLineF(*edge))
        line = self.fontMetrics().height()
        below = frame.bottom_marks(
            across,
            box,
            _WHOLE_PER_LABEL if self._fixed_x else _X_PER_LABEL,
            _TICK,
            _SMALL_TICK,
            _GAP - 2,
            self._fixed_x,
        )
        beside = frame.left_marks(up, box, _Y_PER_LABEL, _TICK, _SMALL_TICK, _GAP)
        for marks, how in (
            (below, flags.AlignHCenter | flags.AlignTop),
            (beside, flags.AlignRight | flags.AlignVCenter),
        ):
            for tick in marks.lines:
                painter.drawLine(QtCore.QLineF(*tick))
            for label in marks.labels:
                painter.drawText(QtCore.QRectF(label.x, label.y, 0, 0), int(how | loose), label.text)
        bottom, left = self._names(below.scale, beside.scale)
        if bottom:
            place = QtCore.QRectF(box.left, self.height() - line - 2, box.width, line)
            painter.drawText(place, int(flags.AlignHCenter | flags.AlignVCenter), bottom)
        if left:
            painter.save()
            start, room = frame.name_place(box, self.fontMetrics().horizontalAdvance(left), self.height())
            painter.translate(2, start)
            painter.rotate(-90)
            painter.drawText(QtCore.QRectF(0, 0, room, line), int(flags.AlignHCenter | flags.AlignVCenter), left)
            painter.restore()

    def _names(self, *scales: str) -> tuple[str, ...]:
        """The names of the bottom and the left axis with the power of ten of their numbers, as they are drawn."""
        return tuple(
            f"{name} ({scale})".strip() if scale else name for name, scale in zip(self._labels, scales, strict=True)
        )

    def axis_names(self) -> tuple[str, ...]:
        """What is written along the bottom and the left axis."""
        box = self._settle()
        across, up = self._view
        per_label = _WHOLE_PER_LABEL if self._fixed_x else _X_PER_LABEL
        return self._names(
            frame.axis(across, box.width, per_label, self._fixed_x).scale,
            frame.upright_axis(up, box.height, _Y_PER_LABEL).scale,
        )

    def _paint_curve(
        self,
        painter: QtGui.QPainter,
        curve: Curve,
        across: frame.Range,
        up: frame.Range,
        box: frame.Box,
        colour: QtGui.QColor,
        width: float,
    ) -> None:
        lines = frame.segments(*curve, across, up, box)
        if len(lines) == 0:
            return
        pen = QtGui.QPen(colour, width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)  # single lines, which Qt draws fast, joined without gaps
        painter.setPen(pen)
        self._lines.resize(len(lines))
        self._lines.ndarray()[:] = lines
        painter.drawLines(*self._lines.drawargs())

    def _paint_thin_curve(
        self,
        painter: QtGui.QPainter,
        curve: Curve,
        across: frame.Range,
        up: frame.Range,
        box: frame.Box,
        colour: QtGui.QColor,
    ) -> None:
        """One pixel wide and in one stroke, which a see-through colour needs: where two single lines meet, it
        would show twice. Qt draws a path this thin fast."""
        px, py = frame.pixels_of(*curve, across, up, box)
        painter.setPen(QtGui.QPen(colour, 1))
        painter.drawPath(pg.arrayToQPath(px, py, connect="finite"))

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
            painter.setPen(QtGui.QPen(self._colours["marker"], 2))
            painter.drawLine(QtCore.QLineF(*frame.upright(self._marker, across, box)))
        if self._reference is not None:
            painter.setPen(QtGui.QPen(self._colours["marker"], 2, QtCore.Qt.PenStyle.DashLine))
            painter.drawLine(QtCore.QLineF(*frame.level(self._reference, up, box)))

    # ---- the mouse -----------------------------------------------------------------------------------
    def zoom_to(self, across: frame.Range | None = None, up: frame.Range | None = None) -> None:
        """Show these ranges, as a user who zoomed to them: that axis then stays, whatever the curves do."""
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
        self.zoom_to(*frame.zoomed_at(across, up, at.x(), at.y(), notches, box, self._floor))

    def pan(self, dx: float, dy: float) -> None:
        """Move the curves by ``dx``, ``dy`` pixels, as a drag does."""
        box = self._settle()
        across, up = self._view
        self.zoom_to(frame.dragged(across, dx, box.width), frame.dragged(up, -dy, box.height, self._floor))

    def stretch(self, dx: float, dy: float, about: QtCore.QPointF) -> None:
        """Zoom around the place ``about`` in the widget, as a drag with the right button over ``dx``, ``dy``
        pixels does: to the right and up is closer. Beside an axis, only that axis zooms."""
        box = self._settle()
        across, up = self._view
        self.zoom_to(*frame.drag_zoomed_at(across, up, about.x(), about.y(), dx, -dy, box, self._floor))

    @override
    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        if not ctrl_held(event) or not event.angleDelta().y():  # a sideways scroll zooms nothing
            event.ignore()  # Qt then offers it to the parent
            return
        self.zoom(event.angleDelta().y() / 120.0, event.position())
        event.accept()

    @override
    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        buttons = (QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.RightButton)
        if event.button() in buttons and self._drag is None:
            self._drag, self._dragging = event.position(), False
            self._pressed, self._button = event.position(), event.button()
        super().mousePressEvent(event)

    @override
    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag is not None and event.buttons() & self._button:
            step = event.position() - self._drag
            # a click that slips a pixel is still a click: it must not stop the axes from following the curve
            far = step.manhattanLength() >= QtWidgets.QApplication.startDragDistance()
            if self._dragging or far:
                self._drag, self._dragging = event.position(), True
                if self._button == QtCore.Qt.MouseButton.LeftButton:
                    self.pan(step.x(), step.y())
                else:
                    self.stretch(step.x(), step.y(), self._pressed)
        super().mouseMoveEvent(event)

    @override
    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == self._button:
            self._drag, self._dragging = None, False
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
        return QtCore.QSize(254, _PREFERRED_HEIGHT)

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(66, 66)
