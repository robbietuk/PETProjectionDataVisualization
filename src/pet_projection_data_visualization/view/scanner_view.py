# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the 3D view of the scanner and the current slice, drawn with ``QPainter``.

It draws what ``viewmodel.scanner_scene`` describes, seen from a ``Camera``. The mouse and the keys only move
the camera: the view never changes the selection. No depth buffer is needed, because everything else lies
inside the detector ring: the far wall is drawn first and the near wall, as a faint outline, last. That also
keeps it free of OpenGL, which is missing on some remote desktops and in the tests.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import Camera, DetectorBoxes, Role, ScannerScene, SceneLine
from ..viewmodel.camera import EYE_DISTANCE
from ._compat import override
from .theme import FONT_SIZE_SMALL, Palette

ACCESSIBLE_NAME = "3D view of the scanner and the current slice"
TIP = (
    "Which lines of response this image is made of. Detectors are simplified; merged bins are drawn as "
    "their average line.\nDrag or arrow keys: rotate. Wheel or + and -: zoom. Double-click or Home: reset."
)
MIN_HEIGHT = 200
DEGREES_PER_PIXEL = 0.5
KEY_STEP = 5.0  # degrees
KEY_ZOOM = 1.2
WHEEL_ZOOM = 1.0015  # per 1/8 degree of the wheel
AXES_LENGTH = 18  # px: the x, y, z axes in the corner

Points = npt.NDArray[np.float64]
Rgba = npt.NDArray[np.uint8]  # (rows, columns, 4)


def _polygon(points: Points) -> QtGui.QPolygonF:
    return QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in points[:, :2].tolist()])


def _faded(colour: str, alpha: int) -> QtGui.QColor:
    result = QtGui.QColor(colour)
    result.setAlpha(alpha)
    return result


def _mixed(a: str, b: str, part: float) -> QtGui.QColor:
    """``a`` with ``part`` (0 to 1) of ``b`` mixed in."""
    p, q = QtGui.QColor(a), QtGui.QColor(b)
    return QtGui.QColor(
        *(
            round(x * (1 - part) + y * part)
            for x, y in ((p.red(), q.red()), (p.green(), q.green()), (p.blue(), q.blue()))
        )
    )


class ScannerView(QtWidgets.QWidget):
    """The scanner's detector boxes, the shapes of the slice and, for a viewgram, its image."""

    def __init__(self, palette: Palette, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.camera = Camera()
        self._palette = palette
        self._boxes: DetectorBoxes | None = None
        self._scene: ScannerScene | None = None
        self._image: Rgba | None = None
        self._panel_image: QtGui.QImage | None = None  # ``_image`` resampled for the scene's panel
        self._drag_from: QtCore.QPointF | None = None
        self._entered_at: QtCore.QPointF | None = None  # on the screen: where the cursor was when it got here
        self.setMinimumHeight(MIN_HEIGHT)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)  # by click or Tab
        self.setAccessibleName(ACCESSIBLE_NAME)
        self.setToolTip(TIP)

    # ------------------------------------------------------------------ what to draw
    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.update()

    def set_scanner(self, boxes: DetectorBoxes | None) -> None:
        self._boxes = boxes
        self.update()

    def set_scene(self, scene: ScannerScene | None) -> None:
        self._scene = scene
        self._panel_image = None
        self.update()

    def set_image(self, image: Rgba | None) -> None:
        """The viewgram on screen, coloured: one RGBA pixel per bin."""
        self._image = image
        self._panel_image = None
        self.update()

    def set_camera(self, camera: Camera) -> None:
        self.camera = camera
        self.update()

    @override
    def sizeHint(self) -> QtCore.QSize:  # noqa: N802 - Qt override
        return QtCore.QSize(260, 240)

    # ------------------------------------------------------------------ mouse and keys -> camera
    @override
    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_from = event.position()
        event.accept()

    @override
    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._drag_from is not None:
            moved = event.position() - self._drag_from
            self._drag_from = event.position()
            self.set_camera(self.camera.rotated(-DEGREES_PER_PIXEL * moved.x(), DEGREES_PER_PIXEL * moved.y()))
        event.accept()

    @override
    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_from = None
        event.accept()

    @override
    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.set_camera(Camera())
        event.accept()

    @override
    def hideEvent(self, event: QtGui.QHideEvent) -> None:  # noqa: N802 - Qt override
        self._drag_from = None  # the release goes elsewhere
        super().hideEvent(event)

    @override
    def enterEvent(self, event: QtGui.QEnterEvent) -> None:  # noqa: N802 - Qt override
        self._entered_at = event.globalPosition()
        super().enterEvent(event)

    @override
    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:  # noqa: N802 - Qt override
        if event.globalPosition() == self._entered_at:
            event.ignore()  # the column was scrolled and brought the view under a resting cursor: scroll on
            return
        self.set_camera(self.camera.zoomed(WHEEL_ZOOM ** event.angleDelta().y()))
        event.accept()  # or the plot column would scroll as well

    @override
    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:  # noqa: N802 - Qt override
        Key = QtCore.Qt.Key
        turns = {
            Key.Key_Left: (KEY_STEP, 0.0),
            Key.Key_Right: (-KEY_STEP, 0.0),  # like dragging that way
            Key.Key_Up: (0.0, -KEY_STEP),
            Key.Key_Down: (0.0, KEY_STEP),
        }
        key = event.key()
        if key in turns:
            self.set_camera(self.camera.rotated(*turns[Key(key)]))
        elif key in (Key.Key_Plus, Key.Key_Equal):  # = is + without Shift on many keyboards
            self.set_camera(self.camera.zoomed(KEY_ZOOM))
        elif key == Key.Key_Minus:
            self.set_camera(self.camera.zoomed(1 / KEY_ZOOM))
        elif key == Key.Key_Home:
            self.set_camera(Camera())
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ drawing
    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if self._boxes is not None:
                self._draw(painter, self._boxes)
            if self.hasFocus():
                painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                painter.setPen(QtGui.QPen(QtGui.QColor(self._palette.accent), 1.5))
                painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1), 4, 4)
        finally:
            painter.end()  # also after an error: an active painter would block the window

    def _project(self, points: Points, extent: float) -> Points:
        return self.camera.project(points, max(self.width(), 1), max(self.height(), 1), extent)

    def _draw(self, painter: QtGui.QPainter, boxes: DetectorBoxes) -> None:
        eye = self.camera.eye_direction()
        towards_eye = EYE_DISTANCE * boxes.extent * eye - boxes.inner.mean(axis=1)
        facing: Points = np.sum(boxes.normals * towards_eye, axis=1)
        distance: Points = np.linalg.norm(towards_eye, axis=1)
        near, order = facing > 0, np.argsort(-distance)  # drawn from far to near
        scene = self._scene
        lit = scene.lit if scene is not None and len(scene.lit) == len(boxes) else np.zeros(len(boxes), dtype=np.bool_)
        inner = self._project(boxes.inner.reshape(-1, 3), boxes.extent).reshape(-1, 4, 3)
        outer = self._project(boxes.outer.reshape(-1, 3), boxes.extent).reshape(-1, 4, 3)
        self._draw_far_wall(painter, boxes, inner, outer, order[~near[order]], lit, eye)
        if scene is not None:
            self._draw_scene(painter, scene, boxes.extent, eye)
        self._draw_near_wall(painter, boxes, inner, outer, order[near[order]], lit, eye)
        self._draw_axes(painter)

    def _draw_far_wall(
        self,
        painter: QtGui.QPainter,
        boxes: DetectorBoxes,
        inner: Points,
        outer: Points,
        order: npt.NDArray[np.intp],
        lit: npt.NDArray[np.bool_],
        eye: Points,
    ) -> None:
        p = self._palette
        edge = QtGui.QPen(QtGui.QColor(p.canvas), 0.8)
        lit_brush = QtGui.QBrush(_mixed(p.surface, p.accent, 0.75))
        # darker or lighter by how squarely a box faces the eye, in a few steps: a brush each
        shades = [QtGui.QBrush(_mixed(p.surface, p.plot_axis, 0.30 + 0.22 * i / 8)) for i in range(9)]
        steps = np.rint(8 * np.abs(boxes.normals @ eye)).astype(int)
        painter.setPen(edge)
        for i in order.tolist():
            painter.setBrush(lit_brush if lit[i] else shades[min(steps[i], 8)])
            painter.drawPolygon(_polygon(inner[i]))
        painter.setBrush(shades[0])
        self._draw_end(painter, boxes, inner, outer, order, eye)

    def _draw_near_wall(
        self,
        painter: QtGui.QPainter,
        boxes: DetectorBoxes,
        inner: Points,
        outer: Points,
        order: npt.NDArray[np.intp],
        lit: npt.NDArray[np.bool_],
        eye: Points,
    ) -> None:
        p = self._palette
        styles = {
            on: (QtGui.QPen(_faded(colour, line), 0.9), QtGui.QBrush(_faded(colour, fill)))
            for on, colour, line, fill in ((True, p.accent, 150, 38), (False, p.plot_axis, 55, 10))
        }
        for i in order.tolist():
            pen, brush = styles[bool(lit[i])]
            painter.setPen(pen)
            painter.setBrush(brush)
            painter.drawPolygon(_polygon(outer[i]))
        painter.setPen(QtGui.QPen(_faded(p.plot_axis, 70), 0.7))
        painter.setBrush(_faded(p.plot_axis, 40))
        self._draw_end(painter, boxes, inner, outer, order, eye)

    @staticmethod
    def _draw_end(
        painter: QtGui.QPainter,
        boxes: DetectorBoxes,
        inner: Points,
        outer: Points,
        drawn: npt.NDArray[np.intp],
        eye: Points,
    ) -> None:
        """The depth of the boxes, at the end of the scanner that faces the eye. From between the planes of the
        two ends, as in a side view, neither can be seen."""
        z = EYE_DISTANCE * boxes.extent * eye[2]
        if boxes.cell_edges[0] <= z <= boxes.cell_edges[-1]:
            return
        cell, (a, b) = (boxes.cells - 1, (2, 3)) if z > 0 else (0, (0, 1))
        for i in drawn[drawn % boxes.cells == cell].tolist():
            painter.drawPolygon(_polygon(np.stack([inner[i, a], inner[i, b], outer[i, b], outer[i, a]])))

    def _draw_scene(self, painter: QtGui.QPainter, scene: ScannerScene, extent: float, eye: Points) -> None:
        p = self._palette
        fill = _faded(p.accent, 60)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        for points in scene.fills:
            painter.drawPolygon(_polygon(self._project(points, extent)))
        front = 0
        if scene.panel is not None:  # which side of the image panel is towards the eye
            view = EYE_DISTANCE * extent * eye - scene.panel.corners.mean(axis=0)
            front = 1 if view @ scene.panel.normal > 0 else -1
        marks = (Role.MARKER, Role.TOF)
        lines = [line for line in scene.lines if line.role not in marks]
        self._draw_lines(painter, [line for line in lines if line.side != front or front == 0], extent)
        if scene.panel is not None:
            self._draw_panel(painter, scene, extent)
            self._draw_lines(painter, [line for line in lines if line.side == front], extent)
        self._draw_lines(painter, [line for line in scene.lines if line.role in marks], extent)

    def _draw_lines(self, painter: QtGui.QPainter, lines: list[SceneLine], extent: float) -> None:
        p = self._palette
        pens = {
            Role.LOR: QtGui.QPen(_faded(p.accent, 150), 1.0),
            Role.OUTLINE: QtGui.QPen(QtGui.QColor(p.accent), 2.0),
            Role.MARKER: QtGui.QPen(QtGui.QColor(p.marker), 2.4),
            Role.TOF: QtGui.QPen(
                QtGui.QColor(p.marker), 7.0, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.FlatCap
            ),
        }  # flat: it ends where the bin does
        if not lines:
            return
        # projected together: a tangential slice has dozens of lines, and most of the time went into numpy calls
        ends = np.cumsum([len(line.points) for line in lines])[:-1]
        together = self._project(np.concatenate([line.points for line in lines]), extent)
        for line, screen in zip(lines, np.split(together, ends)):
            painter.setPen(pens[line.role])
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawPolyline(_polygon(screen))
            if line.role is Role.MARKER:  # a dot on each of the two detectors
                painter.setPen(QtGui.QPen(QtGui.QColor(p.surface), 1.0))
                painter.setBrush(QtGui.QColor(p.marker))
                for x, y in screen[:, :2].tolist():
                    painter.drawEllipse(QtCore.QPointF(x, y), 4.0, 4.0)

    def _draw_panel(self, painter: QtGui.QPainter, scene: ScannerScene, extent: float) -> None:
        panel, p = scene.panel, self._palette
        if panel is None:
            return
        corners = _polygon(self._project(panel.corners, extent))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(_faded(p.surface, 235))
        painter.drawPolygon(corners)
        image = self._image_for_panel(scene)
        if image is not None:
            w, h = image.width(), image.height()
            source = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in ((0, 0), (w, 0), (w, h), (0, h))])
            transform = QtGui.QTransform.quadToQuad(source, corners)
            # seen edge on there is no transform, or one that cannot be inverted: only the outline is left
            if isinstance(transform, QtGui.QTransform) and transform.isInvertible():
                painter.save()
                # smooth only when shrunk: enlarged bins keep their edges, as in the image beside it
                shown = corners.boundingRect()
                painter.setRenderHint(
                    QtGui.QPainter.RenderHint.SmoothPixmapTransform, shown.width() * shown.height() < w * h
                )
                painter.setTransform(transform, True)
                painter.drawImage(QtCore.QPointF(0, 0), image)
                painter.restore()
        painter.setPen(QtGui.QPen(QtGui.QColor(p.accent), 2.0))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawPolygon(corners)

    def _image_for_panel(self, scene: ScannerScene) -> QtGui.QImage | None:
        """The image with a pixel for each even step of the panel, not for each bin."""
        panel, image = scene.panel, self._image
        if panel is None or image is None:
            return None
        if int(panel.rows.max()) >= image.shape[0] or int(panel.columns.max()) >= image.shape[1]:
            return None  # the image of another slice: its own is on the way
        if self._panel_image is None:
            pixels = np.ascontiguousarray(image[panel.rows][:, panel.columns])
            height, width = pixels.shape[:2]
            # .copy(): the QImage must not point into the array, which goes away
            self._panel_image = QtGui.QImage(
                pixels.tobytes(), width, height, 4 * width, QtGui.QImage.Format.Format_RGBA8888
            ).copy()
        return self._panel_image

    def _draw_axes(self, painter: QtGui.QPainter) -> None:
        """Small x, y and z axes in the bottom left corner, turned like the scanner."""
        p = self._palette
        right, up = self.camera.screen_axes()
        ox, oy = 1.6 * AXES_LENGTH, self.height() - 1.6 * AXES_LENGTH
        font = painter.font()
        font.setPixelSize(FONT_SIZE_SMALL)
        painter.setFont(font)
        for i, name in enumerate("xyz"):
            dx, dy = AXES_LENGTH * float(right[i]), -AXES_LENGTH * float(up[i])
            painter.setPen(QtGui.QPen(QtGui.QColor(p.text_muted), 1.5))
            painter.drawLine(QtCore.QPointF(ox, oy), QtCore.QPointF(ox + dx, oy + dy))
            away = 1 + 7 / max(math.hypot(dx, dy), 7.0)  # the letter just beyond the tip
            painter.setPen(QtGui.QColor(p.text))
            painter.drawText(
                QtCore.QRectF(ox + away * dx - 8, oy + away * dy - 8, 16, 16), QtCore.Qt.AlignmentFlag.AlignCenter, name
            )
