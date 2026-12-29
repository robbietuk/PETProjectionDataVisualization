# SPDX-License-Identifier: Apache-2.0
"""The round button of the top bar for updates: an arrow into a tray. During the download a ring around it shows the
progress, and it is green with a tick when the new version can be installed. Drawn here, like the theme switch."""

from __future__ import annotations

from enum import Enum

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .theme import Palette

SIDE = 32  # as high as the theme switch


class IconLook(Enum):
    OFFER = "offer"
    PROGRESS = "progress"
    READY = "ready"


class UpdateIcon(QtWidgets.QAbstractButton):
    def __init__(self, palette: Palette, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._colours = palette
        self.look = IconLook.OFFER
        self.percent = 0
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(SIDE, SIDE)

    def set_palette(self, palette: Palette) -> None:
        self._colours = palette
        self.update()

    def show_state(self, look: IconLook, percent: int, text: str) -> None:
        self.look, self.percent = look, percent
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        p = self._colours
        ready, loading = self.look is IconLook.READY, self.look is IconLook.PROGRESS
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            circle = QtCore.QRectF(self.rect()).adjusted(2, 2, -2, -2)
            line = p.ring if self.hasFocus() else p.text_muted if self.underMouse() else p.border
            painter.setPen(QtGui.QPen(QtGui.QColor(line), 2 if self.hasFocus() else 1))
            painter.setBrush(QtGui.QColor(p.surface if loading else p.success if ready else p.accent))
            painter.drawEllipse(circle)
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            if loading:
                painter.setPen(self._pen(p.accent, 3))
                painter.drawArc(circle, 90 * 16, round(-360 * 16 * self.percent / 100))
            painter.setPen(self._pen(p.accent if loading else p.surface if ready else p.on_accent, 2))
            c = circle.center()
            if ready:
                painter.drawPolyline(
                    [c + QtCore.QPointF(-5, 0.5), c + QtCore.QPointF(-1.5, 4), c + QtCore.QPointF(5, -3.5)]
                )
                return
            painter.drawLine(c + QtCore.QPointF(0, -6), c + QtCore.QPointF(0, 2))
            painter.drawPolyline(
                [c + QtCore.QPointF(-3.5, -1), c + QtCore.QPointF(0, 2.5), c + QtCore.QPointF(3.5, -1)]
            )
            painter.drawLine(c + QtCore.QPointF(-5, 6), c + QtCore.QPointF(5, 6))
        finally:
            painter.end()

    @staticmethod
    def _pen(colour: str, width: float) -> QtGui.QPen:
        pen = QtGui.QPen(QtGui.QColor(colour), width)
        pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        return pen
