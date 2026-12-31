# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The colour bar beside the image: the histogram of the slice, the numbers of its axis, the two level handles
and the strip of colours, drawn in one paint.

It stands where pyqtgraph's ``HistogramLUTItem`` stood, which is five items in a layout of their own (an axis, a
view box with a curve and a region of two lines, a gradient with its handles). Every slice changed the curve
and the range, and so painted and laid out all of them: about a fifth of a step (docs/UPDATE_SPEED.md, "Fourth
round"). The methods that the pane calls keep the names they had there.

The arithmetic is in ``viewmodel/level_bar.py`` and ``viewmodel/plot_frame.py``; this file only paints, and
turns the mouse into new levels or a new range of the axis.
"""

from __future__ import annotations

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import level_bar as bar
from ..viewmodel import plot_frame as frame
from ._compat import override
from .plot_mouse import ctrl_held
from .styling import LEVEL_RANGE_ALPHA

_PAD = 9  # above and below the axis: half a line of its numbers
_HISTOGRAM = 45  # the width of the histogram
_LINK = 10  # between the histogram and the strip: the lines from the levels to the ends of the strip cross it
_STRIP = 15  # the width of the strip of colours
_EDGE = 3  # right of the strip
_TICK, _SMALL_TICK, _GAP = 6, 3, 4
_PER_LABEL = 40  # pixels of axis for each number, as pyqtgraph spaced them
_REACH = 5  # a press this near a level takes hold of it
_SLACK = 10  # the room for the numbers gets narrower only when this much is spare
_STRIP_COLOURS = 256  # guardlint: ignore[python/no-fixed-colour] how many colours, not a colour
# guardlint: ignore[python/no-fixed-colour] how many colours, not a colour
_IMAGE_COLOURS = 512  # as pyqtgraph gave an image that is not of 8-bit numbers
_HISTOGRAM_ALPHA = 110  # 0-255: the fill of the histogram, in the colour of the axis
_SHADE_ALPHA = 100  # 0-255: the dark line under each line to the strip, which keeps it visible on any colour


class ColourBar(pg.GraphicsWidget):
    """Shows the levels of an image and lets the mouse change them.

    A drag of a level line moves that level, a drag between the two moves both; ``sigLevelsChanged`` tells of
    every move and ``sigLevelChangeFinished`` of the release. With Ctrl, the wheel zooms the axis and a drag
    slides it. The strip of colours takes no mouse: the view model owns the colour map."""

    sigLevelsChanged = QtCore.Signal(object)
    sigLevelChangeFinished = QtCore.Signal(object)
    sigLookupTableChanged = QtCore.Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self._image: pg.ImageItem | None = None
        self._histogram: bar.Histogram | None = None
        self._levels: frame.Range = (0.0, 1.0)
        self._view: frame.Range = (0.0, 1.0)
        self._follows = True  # the axis shows all of the histogram and the levels, whatever they become
        self._map: pg.ColorMap | None = None
        self._strip = QtGui.QImage()
        self._colours = {"axis": QtGui.QColor(), "ring": QtGui.QColor()}
        self._numbers = 0.0  # the room for the numbers of the axis
        self._held: bar.Grip | None = None
        self._hovered: bar.Grip | None = None
        self._slides = False  # this drag slides the axis
        self._zooms = False  # this drag zooms the axis
        self._at_press: frame.Range = (0.0, 1.0)  # the levels, or the range of the axis, when the drag began
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Expanding)
        self._settle()

    # ---- what the pane sets and asks -----------------------------------------------------------------
    def setImageItem(self, img: pg.ImageItem) -> None:
        """Show the histogram of ``img`` from now on, and give it this bar's levels and colours."""
        self._image = img
        img.sigImageChanged.connect(self._read_image)
        img.setLevels(self._levels)  # an image without levels cannot be painted
        if self._map is not None:
            img.setLookupTable(self.getLookupTable(_IMAGE_COLOURS))
        self._read_image()

    def set_colour_map(self, colours: pg.ColorMap) -> None:
        self._map = colours
        pixels = bar.strip(self.getLookupTable(_STRIP_COLOURS))
        picture = QtGui.QImage(pixels, 1, _STRIP_COLOURS, 3, QtGui.QImage.Format.Format_RGB888)
        self._strip = picture.copy()  # its own pixels: the first one borrows ``pixels``
        if self._image is not None:
            self._image.setLookupTable(self.getLookupTable(_IMAGE_COLOURS))
        self.update()
        self.sigLookupTableChanged.emit(self)

    def getLookupTable(self, n: int) -> bar.Table:
        """``n`` colours from the lowest level to the highest, one row of red, green, blue each."""
        if self._map is None:
            raise ValueError("the colour bar has no colour map yet")
        return self._map.getLookupTable(0.0, 1.0, n, alpha=False)

    def set_colours(self, *, axis: QtGui.QColor | str, ring: QtGui.QColor | str) -> None:
        """``axis``: the numbers, the ticks and the histogram; ``ring``: the levels and the range between them."""
        self._colours = {"axis": QtGui.QColor(axis), "ring": QtGui.QColor(ring)}
        self._settle()  # a new theme can come with another font
        self.update()

    def getLevels(self) -> frame.Range:
        return self._levels

    def setLevels(self, min: float, max: float) -> None:
        levels = (float(min), float(max))
        if levels == self._levels:
            return
        self._levels = levels
        if self._image is not None:
            self._image.setLevels(levels)
        if self._held is None:  # not under a level that the mouse holds: it would run from the mouse
            self._follow()
        self.update()
        self.sigLevelsChanged.emit(self)

    def getHistogramRange(self) -> frame.Range:
        """The range of the axis."""
        return self._view

    def setHistogramRange(self, mn: float, mx: float, padding: float = 0.1) -> None:
        """Pin the axis to ``mn..mx``, with the share ``padding`` of that added at each end."""
        self._follows = False
        self._show(bar.padded(mn, mx, padding))

    def autoHistogramRange(self) -> None:
        """Let the axis follow the histogram and the levels again."""
        self._follows = True
        self._follow()

    def axis_contains(self, scene_pos: QtCore.QPointF) -> bool:
        """Whether ``scene_pos`` is on the histogram or the numbers of its axis, not on the strip of colours."""
        at = self.mapFromScene(scene_pos)
        return self.rect().contains(at) and at.x() < self.histogram_box().right

    def histogram_box(self) -> frame.Box:
        """Where the histogram is drawn, in this item's coordinates."""
        return bar.histogram_box(self._numbers, _GAP + _TICK, _PAD, _HISTOGRAM, self.size().height())

    def strip_rect(self) -> QtCore.QRectF:
        """Where the strip of colours is drawn, in this item's coordinates."""
        box = self.histogram_box()
        return QtCore.QRectF(bar.strip_left(box, _LINK), box.top, _STRIP, box.height)

    def place_of(self, level: float) -> QtCore.QPointF:
        """The middle of the histogram at ``level``, in this item's coordinates."""
        return QtCore.QPointF(*bar.level_place(level, self._view, self.histogram_box()))

    # ---- keeping up ----------------------------------------------------------------------------------
    def _read_image(self) -> None:
        image = self._image.image if self._image is not None else None
        self._histogram = bar.level_histogram(image) if image is not None else None
        self._follow()
        self.update()

    def _follow(self) -> None:
        if self._follows:
            self._show(bar.shown_range(self._histogram, self._levels, self.histogram_box().height))

    def _show(self, view: frame.Range) -> None:
        if view != self._view:
            self._view = view
            self._settle()
            self.update()

    def _settle(self) -> None:
        """Make the bar as wide as the numbers of its axis need."""
        metrics = QtGui.QFontMetricsF(self._font())
        texts = ("000", *frame.numbers(self._view, self.histogram_box().height, _PER_LABEL, plain=True))
        self._numbers = bar.room_for([metrics.horizontalAdvance(text) for text in texts], self._numbers, _SLACK)
        width = self._numbers + _GAP + _TICK + _HISTOGRAM + _LINK + _STRIP + _EDGE
        if width != self.minimumWidth():
            self.setFixedWidth(width)

    def _font(self) -> QtGui.QFont:
        """The font of the numbers: that of the view that shows the bar, which a style sheet may have set."""
        scene = self.scene()
        views = scene.views() if scene is not None else []
        return views[0].viewport().font() if views else self.font()

    @override
    def resizeEvent(self, event: QtWidgets.QGraphicsSceneResizeEvent) -> None:
        super().resizeEvent(event)
        self._follow()  # the room around the histogram is in pixels
        self._settle()

    # ---- painting ------------------------------------------------------------------------------------
    @override
    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        box, view = self.histogram_box(), self._view
        axis, ring = self._colours["axis"], self._colours["ring"]
        flags = QtCore.Qt.AlignmentFlag
        painter.setFont(self._font())  # the one that ``_settle`` made room for
        painter.setPen(QtGui.QPen(axis, 1))
        painter.drawLine(QtCore.QLineF(box.left, box.top, box.left, box.bottom))
        marks = frame.left_marks(view, box, _PER_LABEL, _TICK, _SMALL_TICK, _GAP, plain=True)
        for tick in marks.lines:
            painter.drawLine(QtCore.QLineF(*tick))
        how = int(flags.AlignRight | flags.AlignVCenter | QtCore.Qt.TextFlag.TextDontClip)
        for label in marks.labels:
            painter.drawText(QtCore.QRectF(label.x, label.y, 0, 0), how, label.text)

        painter.setClipRect(QtCore.QRectF(box.left, box.top, box.width, box.height))
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        if self._histogram is not None:
            px, py = bar.outline(self._histogram, view, box)
            if px.size:
                fill = QtGui.QColor(axis)
                fill.setAlpha(_HISTOGRAM_ALPHA)
                painter.setBrush(fill)
                painter.drawPath(pg.arrayToQPath(px, py))
        low, high = bar.level_places(self._levels, view, box)
        between = QtGui.QColor(ring)
        between.setAlpha(LEVEL_RANGE_ALPHA)
        painter.fillRect(QtCore.QRectF(QtCore.QPointF(box.left, high), QtCore.QPointF(box.right, low)), between)
        for grip, y in (("low", low), ("high", high)):
            wide = self._hovered in (grip, "both") or self._held in (grip, "both")
            painter.setPen(QtGui.QPen(ring, 2.5 if wide else 1.5))
            painter.drawLine(QtCore.QLineF(box.left, y, box.right, y))
        painter.setClipping(False)

        strip = self.strip_rect()
        links = (
            QtCore.QLineF(QtCore.QPointF(box.right, low), strip.bottomLeft()),
            QtCore.QLineF(QtCore.QPointF(box.right, high), strip.topLeft()),
        )
        shade = QtGui.QColor(0, 0, 0, _SHADE_ALPHA)  # guardlint: ignore[python/no-fixed-colour] a shadow
        for pen in (QtGui.QPen(shade, 3), QtGui.QPen(ring, 1.5)):
            painter.setPen(pen)
            painter.drawLines(links)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, False)
        painter.drawImage(strip, self._strip)

    # ---- the mouse -----------------------------------------------------------------------------------
    def _grip_at(self, at: QtCore.QPointF) -> bar.Grip | None:
        box = self.histogram_box()
        if not box.left <= at.x() <= box.right:
            return None
        return bar.grip(at.y(), self._levels, self._view, box, _REACH)

    def hoverEvent(self, ev: pg.HoverEvent) -> None:
        """Called by pyqtgraph's scene while the mouse is over the bar: the level under it is drawn wider."""
        hovered = None if ev.isExit() else self._grip_at(ev.pos())
        if hovered != self._hovered:
            self._hovered = hovered
            self.update()

    def mouseDragEvent(self, ev: pg.MouseDragEvent) -> None:
        """Called by pyqtgraph's scene for every move of a drag that began on the bar."""
        box, left = self.histogram_box(), ev.button() == QtCore.Qt.MouseButton.LeftButton
        if ev.isStart():
            pressed = ev.buttonDownPos()
            on_the_axis = ctrl_held(ev) and pressed.x() < box.right
            self._held = self._grip_at(pressed) if left else None
            self._slides = left and self._held is None and on_the_axis
            self._zooms = ev.button() == QtCore.Qt.MouseButton.RightButton and on_the_axis
            self._at_press = self._levels if self._held is not None else self._view
        if not (self._slides or self._zooms) and self._held is None:
            ev.ignore()
            return
        ev.accept()
        down = ev.pos().y() - ev.buttonDownPos().y()
        if self._zooms:
            self._follows = False
            self._show(bar.zoomed_by_drag(self._at_press, ev.buttonDownPos().y(), -down, box))
        elif self._slides:
            self._follows = False
            self._show(frame.dragged(self._at_press, -down, box.height))
        elif self._held is not None:
            self.setLevels(*bar.moved_levels(self._held, self._at_press, bar.level_change(down, self._view, box)))
        if ev.isFinish():
            moved_a_level = self._held is not None
            self._held, self._slides, self._zooms = None, False, False
            self.update()
            if moved_a_level:
                self.sigLevelChangeFinished.emit(self)
                self._follow()  # only now, and only if the listeners did not pin the axis

    @override
    def wheelEvent(self, event: QtWidgets.QGraphicsSceneWheelEvent) -> None:
        """With Ctrl, zoom the axis around the level under the mouse."""
        vertical = event.orientation() == QtCore.Qt.Orientation.Vertical
        if not (vertical and event.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier):
            event.ignore()
            return
        event.accept()
        self._follows = False
        self._show(bar.zoomed_about(self._view, event.pos().y(), event.delta() / 120, self.histogram_box()))
