# SPDX-License-Identifier: Apache-2.0
"""The light/dark switch of the top bar: a small track with a sun and a moon, and a knob on the one in use.

The icons are drawn here with the active palette's colours, so they are sharp on every screen and need no
image files."""

from __future__ import annotations

import math

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .theme import DARK, LIGHT, Palette

SLIDE_MS = 180  # how long the knob takes to the other side
ICON_RADIUS = 6.5


def draw_sun(painter: QtGui.QPainter, centre: QtCore.QPointF, colour: QtGui.QColor) -> None:
    pen = QtGui.QPen(colour, 1.6)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    for i in range(8):
        ray = QtCore.QPointF(math.cos(i * math.pi / 4), math.sin(i * math.pi / 4))
        painter.drawLine(centre + ray * (ICON_RADIUS - 1.3), centre + ray * ICON_RADIUS)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawEllipse(centre, ICON_RADIUS * 0.5, ICON_RADIUS * 0.5)


def draw_moon(painter: QtGui.QPainter, centre: QtCore.QPointF, colour: QtGui.QColor) -> None:
    disc, bite = QtGui.QPainterPath(), QtGui.QPainterPath()
    disc.addEllipse(centre, ICON_RADIUS * 0.9, ICON_RADIUS * 0.9)
    bite.addEllipse(
        centre + QtCore.QPointF(ICON_RADIUS * 0.55, -ICON_RADIUS * 0.4), ICON_RADIUS * 0.8, ICON_RADIUS * 0.8
    )
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawPath(disc.subtracted(bite))


class ThemeSwitch(QtWidgets.QAbstractButton):
    """Checked means dark. ``themeChosen(name)`` fires for user input only; ``set_palette`` follows a change of
    theme made elsewhere without firing it."""

    themeChosen = QtCore.Signal(str)

    def __init__(self, palette: Palette, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self._slide = QtCore.QVariantAnimation(self)
        self._slide.setDuration(SLIDE_MS)
        self._slide.setEasingCurve(QtCore.QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._on_slide)
        self.clicked.connect(self._on_clicked)
        self.set_palette(palette)

    def _on_slide(self, _value: object) -> None:
        self.update()

    def _on_clicked(self, dark: bool) -> None:
        self.themeChosen.emit(DARK.name if dark else LIGHT.name)

    def set_palette(self, palette: Palette) -> None:
        self._colours = palette
        dark = palette.name == DARK.name
        self.setChecked(dark)
        self.setAccessibleName("Dark theme")  # read out as a check box: "Dark theme, checked"
        self.setToolTip(f"Switch to the {'light' if dark else 'dark'} theme")
        end = 1.0 if dark else 0.0
        if self.isVisible():
            self._slide.setStartValue(self.knob_position())
            self._slide.setEndValue(end)
            self._slide.start()
        else:
            self._slide.stop()
            self._slide.setStartValue(end)
            self._slide.setEndValue(end)
        self.update()

    def knob_position(self) -> float:
        """0 on the sun, 1 on the moon, in between while the knob slides."""
        value = self._slide.currentValue()
        return float(value) if isinstance(value, (int, float)) else (1.0 if self.isChecked() else 0.0)

    @override
    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(62, 32)

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = self._colours
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            track = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
            line = p.ring if self.hasFocus() else p.text_muted if self.underMouse() else p.border
            painter.setPen(QtGui.QPen(QtGui.QColor(line), 2 if self.hasFocus() else 1))
            painter.setBrush(QtGui.QColor(p.surface))
            painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)
            half = track.height() / 2
            sun = QtCore.QPointF(track.left() + half, track.center().y())
            moon = QtCore.QPointF(track.right() - half, track.center().y())
            at = self.knob_position()
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QColor(p.accent))
            painter.drawEllipse(sun + (moon - sun) * at, half - 3, half - 3)
            on, off = QtGui.QColor(p.on_accent), QtGui.QColor(p.text_muted)
            draw_sun(painter, sun, on if at < 0.5 else off)
            draw_moon(painter, moon, off if at < 0.5 else on)
        finally:
            painter.end()
