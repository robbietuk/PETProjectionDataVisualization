# SPDX-License-Identifier: Apache-2.0
"""Soft shadows under the raised surfaces (Qt stylesheets have none).

A shadow is a small blurred picture, made once and stretched to the size of its surface like a frame (its
corners keep their size). Nothing is blurred again when a surface is resized or a plot on it is redrawn,
which is what a live ``QGraphicsDropShadowEffect`` would do on every mouse move over the image.

``Shadows`` paints them for the widget that holds the surfaces, underneath them; ``ShadowedWidget`` and
``ShadowedSplitter`` are such holders, and ``FloatingShadow`` is one for a panel that floats over others.
The colour is the ``Shadow`` role of ``styling.theme_colours``, from the active ``Palette``.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .styling import theme_colours
from .theme import CARD, Elevation


def shadow_tile(level: Elevation, colour: QtGui.QColor, ratio: float) -> QtGui.QImage:
    """The shadow of the smallest surface of ``level``: its corners and a one-pixel middle to stretch.
    ``ratio`` is the device pixel ratio of the screen."""
    blur, radius = round(level.blur * ratio), round(level.radius * ratio)
    side = 2 * (blur + corner_size(level, ratio)) + 1
    # a rounded square: the distance of every pixel to the square's inner, unrounded part
    # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
    from_edge = np.abs(np.arange(side) - side // 2) - (side // 2 - blur - radius)
    # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
    outside = np.hypot(np.maximum(from_edge, 0)[:, None], np.maximum(from_edge, 0)[None, :])
    # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
    shape = np.clip(radius + 0.5 - outside, 0.0, 1.0)
    # blurred with a Gaussian, along the rows and then along the columns
    sigma = max(blur / 2.5, 0.5)
    # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
    kernel = np.exp(-0.5 * (np.arange(-blur, blur + 1) / sigma) ** 2)
    kernel /= kernel.sum()
    for _ in range(2):
        # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
        shape = np.stack([np.convolve(line, kernel, mode="same") for line in shape]).T
    # guardlint: ignore[python/no-numpy-maths-in-view] a shadow, not data
    alpha = np.rint(shape * colour.alpha() * level.strength).clip(0, 255).astype(np.uint32)
    pixels = np.ascontiguousarray((alpha << 24) | (colour.rgb() & 0xFFFFFF))
    image = QtGui.QImage(pixels.tobytes(), side, side, 4 * side, QtGui.QImage.Format.Format_ARGB32)
    return image.convertToFormat(QtGui.QImage.Format.Format_ARGB32_Premultiplied)  # its own copy of the pixels


def corner_size(level: Elevation, ratio: float) -> int:
    """How far (device pixels) the rounding and the blur of a corner reach into the surface."""
    return round(level.blur * ratio) + round(level.radius * ratio)


class Shadows:
    """The shadows of some surfaces inside a host widget, which calls ``paint(self)`` from its paint event.

    Not an event filter on the surfaces: Python filters still run while Qt tears a window down at exit.
    It holds no reference to the host: that would be a cycle, which leaves an unused host to Python's garbage
    collector, and that may delete it while Qt is going through all widgets to restyle them (a crash)."""

    def __init__(self) -> None:
        self._surfaces: list[tuple[QtWidgets.QWidget, Elevation]] = []
        self._painted: list[QtCore.QRect] = []  # where the surfaces were at the last paint
        self._tiles: dict[tuple[Elevation, int, float], QtGui.QImage] = {}

    def add(self, surface: QtWidgets.QWidget, level: Elevation = CARD) -> None:
        self._surfaces.append((surface, level))

    @staticmethod
    def _place_of(host: QtWidgets.QWidget, surface: QtWidgets.QWidget) -> QtCore.QRect:
        if not surface.isVisible():
            return QtCore.QRect()
        return QtCore.QRect(host.mapFromGlobal(surface.mapToGlobal(QtCore.QPoint(0, 0))), surface.size())

    def paint(self, host: QtWidgets.QWidget, exposed: QtCore.QRect | None = None) -> None:
        """Paint the shadows. ``exposed`` is the part of the host that is being painted, from its paint event:
        a shadow whose surface covers all of that part is left out, because none of it would be seen. A text
        that changes on a card asks for such a paint many times a second."""
        places = [self._place_of(host, surface) for surface, _ in self._surfaces]
        if places != self._painted:
            # Qt repaints only the area that a moved, resized or hidden surface covers or uncovers, not the
            # shadow around it: paint all of the host once more
            self._painted = places
            host.update()
        painter = QtGui.QPainter(host)
        try:
            for place, (_, level) in zip(places, self._surfaces, strict=True):
                if not place.isEmpty() and not self._covers(place, level, exposed):
                    self._paint_one(painter, place, level, self._tile(host, level), host.devicePixelRatioF())
        finally:
            painter.end()

    @staticmethod
    def _covers(surface: QtCore.QRect, level: Elevation, exposed: QtCore.QRect | None) -> bool:
        """Whether ``exposed`` lies on the surface, away from its rounded corners, where the surface hides its
        own shadow."""
        if exposed is None or exposed.isEmpty():
            return False
        return surface.adjusted(level.radius, level.radius, -level.radius, -level.radius).contains(exposed)

    def _tile(self, host: QtWidgets.QWidget, level: Elevation) -> QtGui.QImage:
        colour = theme_colours(host).color(QtGui.QPalette.ColorRole.Shadow)
        key = (level, colour.rgba(), host.devicePixelRatioF())
        if key not in self._tiles:
            self._tiles = {k: tile for k, tile in self._tiles.items() if k[1:] == key[1:]}  # drop the other theme's
            self._tiles[key] = shadow_tile(level, colour, key[2])
        return self._tiles[key]

    @staticmethod
    def _paint_one(
        painter: QtGui.QPainter, surface: QtCore.QRect, level: Elevation, tile: QtGui.QImage, ratio: float
    ) -> None:
        area = QtCore.QRectF(surface).adjusted(-level.blur, -level.blur, level.blur, level.blur)
        area.translate(0, level.offset)
        inner = tile.width() // 2  # device pixels from the tile's edge to its middle pixel
        corner = min(inner / ratio, area.width() / 2, area.height() / 2)
        # (start, length) of the three parts, on the tile and on the widget
        source = ((0, inner), (inner, 1), (inner + 1, inner))
        across = (
            (area.left(), corner),
            (area.left() + corner, area.width() - 2 * corner),
            (area.right() - corner, corner),
        )
        down = (
            (area.top(), corner),
            (area.top() + corner, area.height() - 2 * corner),
            (area.bottom() - corner, corner),
        )
        for (sy, sh), (y, h) in zip(source, down, strict=True):
            for (sx, sw), (x, w) in zip(source, across, strict=True):
                if w > 0 and h > 0:
                    painter.drawImage(QtCore.QRectF(x, y, w, h), tile, QtCore.QRectF(sx, sy, sw, sh))


class ShadowedWidget(QtWidgets.QWidget):
    """A plain container that paints the shadows of the surfaces added to ``shadows``."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.shadows = Shadows()

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        self.shadows.paint(self, event.rect())


class ShadowedSplitter(QtWidgets.QSplitter):
    """A splitter that paints the shadows of the surfaces added to ``shadows``."""

    def __init__(self, orientation: QtCore.Qt.Orientation, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(orientation, parent)
        self.shadows = Shadows()

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        self.shadows.paint(self, event.rect())


class FloatingShadow(QtWidgets.QWidget):
    """The shadow of ``panel``, a widget that floats over its siblings. It lies just under the panel and
    follows it; the mouse goes through it."""

    def __init__(self, panel: QtWidgets.QWidget, level: Elevation) -> None:
        super().__init__()
        self._panel, self._level = panel, level
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setVisible(False)
        self._shadows = Shadows()
        self._shadows.add(panel, level)

    def follow(self, shown: bool | None = None) -> None:
        """Take the panel's place on the screen; call it after moving, showing or hiding the panel. ``shown``
        overrides whether there is a shadow: None means whenever the panel is not hidden."""
        host = self._panel.parentWidget()
        shown = not self._panel.isHidden() if shown is None else shown
        if host is None:
            return
        if self.parentWidget() is not host:
            self.setParent(host)
        reach = math.ceil(self._level.blur + self._level.offset)
        self.setGeometry(self._panel.geometry().adjusted(-reach, -reach, reach, reach))
        self.setVisible(shown)
        if shown:
            self.stackUnder(self._panel)

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        self._shadows.paint(self, event.rect())
