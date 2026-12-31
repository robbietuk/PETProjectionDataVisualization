# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the 3D view of the scanner and the current slice, drawn with ``QPainter``.

It paints the shapes that ``viewmodel.scanner_picture`` lays out for its ``Camera``. The mouse and the keys
only move the camera: the view never changes the selection. ``QPainter`` keeps it free of OpenGL, which is
missing on some remote desktops and in the tests.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Final, NamedTuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import Camera, DetectorBoxes, Role, ScannerScene
from ..viewmodel.scanner_picture import (
    LETTER_GAP,
    SHADES,
    FlatBox,
    FlatLine,
    PanelSize,
    Polygon,
    Rgba,
    ScannerPicture,
    Walls,
    draw_axes,
    draw_scanner,
    draw_walls,
    panel_pixels,
    panel_texture,
)
from ._compat import override
from .keys import keys_text
from .label_text import hint
from .styling import keep_paints_all_of_itself
from .theme import FONT_SIZE_SMALL, Palette

ACCESSIBLE_NAME = "3D view of the scanner and the current slice"
MIN_HEIGHT = 100
DEGREES_PER_PIXEL = 0.5
KEY_STEP = 5.0  # degrees
KEY_ZOOM = 1.2
WHEEL_ZOOM = 1.0015  # per 1/8 degree of the wheel
AXES_LENGTH = 18  # px: the x, y, z axes in the corner
LETTER_BOX = 16  # px: the square that each of their letters is centred in
# px from the left and bottom edges to where the axes meet: whichever way they point, the letters stay clear of the edge
AXES_MARGIN = AXES_LENGTH + LETTER_GAP + LETTER_BOX / 2 + 2

# what each key makes of the camera; the help is made from these
_Key = QtCore.Qt.Key
_CameraKeys = Mapping[QtCore.Qt.Key, Callable[[Camera], Camera]]
TURN_KEYS: Final[_CameraKeys] = {
    _Key.Key_Left: lambda camera: camera.rotated(KEY_STEP, 0.0),
    _Key.Key_Right: lambda camera: camera.rotated(-KEY_STEP, 0.0),  # like dragging that way
    _Key.Key_Up: lambda camera: camera.rotated(0.0, -KEY_STEP),
    _Key.Key_Down: lambda camera: camera.rotated(0.0, KEY_STEP),
}
ZOOM_KEYS: Final[_CameraKeys] = {
    _Key.Key_Plus: lambda camera: camera.zoomed(KEY_ZOOM),
    _Key.Key_Equal: lambda camera: camera.zoomed(KEY_ZOOM),  # = is + without Shift on many keyboards
    _Key.Key_Minus: lambda camera: camera.zoomed(1 / KEY_ZOOM),
}
RESET_KEYS: Final[_CameraKeys] = {_Key.Key_Home: lambda _: Camera()}
KEYS: Final[_CameraKeys] = {**TURN_KEYS, **ZOOM_KEYS, **RESET_KEYS}
KEY_HELP = (
    keys_text(TURN_KEYS, ZOOM_KEYS, RESET_KEYS),
    "Rotate, zoom or reset the scanner view, once it is clicked",
)

TIP = (
    "Which lines of response this image is made of. Detectors are simplified; merged bins are drawn as "
    f"their average line.\nDrag or {keys_text(TURN_KEYS).lower()}: rotate. Wheel or {keys_text(ZOOM_KEYS)}: zoom. "
    f"Double-click or {keys_text(RESET_KEYS)}: reset."
)


def _polygon(points: Polygon) -> QtGui.QPolygonF:
    return QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in points])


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


class _WallShapes(NamedTuple):
    """The walls of one camera, widget size and palette, ready for the painter. Kept from one paint to the next:
    a step to another slice changes which boxes are lit, and nothing else about the hundreds of boxes. So each
    wall is kept as a picture of all its boxes unlit, and only the lit boxes are drawn again, over it."""

    boxes: DetectorBoxes
    camera: Camera
    size: tuple[int, int]
    ratio: float  # device pixels per pixel of the pictures
    walls: Walls
    far: list[tuple[FlatBox, QtGui.QPolygonF]]
    far_unlit: QtGui.QPixmap
    near: list[tuple[FlatBox, QtGui.QPolygonF]]
    near_unlit: QtGui.QPixmap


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
        self._texture: QtGui.QImage | None = None  # ``_panel_image`` in the size it was last painted in
        self._wall_shapes: _WallShapes | None = None  # of the last paint
        self._drag_from: QtCore.QPointF | None = None
        self._entered_at: QtCore.QPointF | None = None  # on the screen: where the cursor was when it got here
        self.setMinimumHeight(MIN_HEIGHT)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)  # by click or Tab
        self.setAccessibleName(ACCESSIBLE_NAME)
        # it fills its area itself (paintEvent), so Qt need not have the widgets under it paint there first
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setToolTip(hint(TIP))

    # ------------------------------------------------------------------ what to draw
    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self._wall_shapes = None  # their pictures have the old colours
        self.update()

    def set_scanner(self, boxes: DetectorBoxes | None) -> None:
        self._boxes = boxes
        self.update()

    def set_scene(self, scene: ScannerScene | None) -> None:
        self._scene = scene
        self._panel_image = self._texture = None
        self.update()

    def set_image(self, image: Rgba | None) -> None:
        """The viewgram on screen, coloured: one RGBA pixel per bin."""
        self._image = image
        self._panel_image = self._texture = None
        self.update()

    def set_camera(self, camera: Camera) -> None:
        self.camera = camera
        self.update()

    @override
    def event(self, event: QtCore.QEvent) -> bool:
        done = super().event(event)
        keep_paints_all_of_itself(self, event)
        return done

    @override
    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(260, 240)

    # ------------------------------------------------------------------ mouse and keys -> camera
    @override
    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_from = event.position()
        event.accept()

    @override
    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if self._drag_from is not None:
            moved = event.position() - self._drag_from
            self._drag_from = event.position()
            self.set_camera(self.camera.rotated(-DEGREES_PER_PIXEL * moved.x(), DEGREES_PER_PIXEL * moved.y()))
        event.accept()

    @override
    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._drag_from = None
        event.accept()

    @override
    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.set_camera(Camera())
        event.accept()

    @override
    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        self._drag_from = None  # the release goes elsewhere
        super().hideEvent(event)

    @override
    def enterEvent(self, event: QtGui.QEnterEvent) -> None:
        self._entered_at = event.globalPosition()
        super().enterEvent(event)

    @override
    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        if event.globalPosition() == self._entered_at:
            event.ignore()  # the column was scrolled and brought the view under a resting cursor: scroll on
            return
        self.set_camera(self.camera.zoomed(WHEEL_ZOOM ** event.angleDelta().y()))
        event.accept()  # or the plot column would scroll as well

    @override
    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        # compared as numbers: Qt has no name for the keys of some alphabets
        change = next((change for key, change in KEYS.items() if key == event.key()), None)
        if change is not None:
            self.set_camera(change(self.camera))
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------ drawing
    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        try:
            painter.fillRect(self.rect(), QtGui.QColor(self._palette.surface))  # the card it lies on
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            if self._boxes is not None:
                shapes = self._shapes_of_walls(self._boxes)
                picture = draw_scanner(self._boxes, self._scene, self.camera, *shapes.size, shapes.walls)
                self._draw(painter, picture, shapes)
            if self.hasFocus():
                painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                painter.setPen(QtGui.QPen(QtGui.QColor(self._palette.ring), 1.5))
                painter.drawRoundedRect(QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1), 4, 4)
        finally:
            painter.end()  # also after an error: an active painter would block the window

    def _shapes_of_walls(self, boxes: DetectorBoxes) -> _WallShapes:
        size, ratio = (self.width(), self.height()), self.devicePixelRatioF()
        kept = self._wall_shapes
        if (
            kept is None
            or kept.boxes is not boxes
            or kept.camera != self.camera
            or kept.size != size
            or kept.ratio != ratio
        ):
            walls = draw_walls(boxes, self.camera, *size)
            far = [(box, _polygon(box.corners)) for box in walls.far]
            near = [(box, _polygon(box.corners)) for box in walls.near]
            far_end, near_end = ([_polygon(side) for side in sides] for sides in (walls.far_end, walls.near_end))
            kept = self._wall_shapes = _WallShapes(
                boxes,
                self.camera,
                size,
                ratio,
                walls,
                far,
                self._picture_of(size, ratio, lambda painter: self._draw_far_wall_unlit(painter, far, far_end)),
                near,
                self._picture_of(size, ratio, lambda painter: self._draw_near_wall_unlit(painter, near, near_end)),
            )
        return kept

    @staticmethod
    def _picture_of(size: tuple[int, int], ratio: float, draw: Callable[[QtGui.QPainter], None]) -> QtGui.QPixmap:
        """What ``draw`` paints on a widget of ``size``, on a see-through ground."""
        picture = QtGui.QPixmap(max(1, math.ceil(size[0] * ratio)), max(1, math.ceil(size[1] * ratio)))
        picture.setDevicePixelRatio(ratio)
        picture.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(picture)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            draw(painter)
        finally:
            painter.end()
        return picture

    def _draw(self, painter: QtGui.QPainter, picture: ScannerPicture, shapes: _WallShapes) -> None:
        lit: list[bool] = picture.lit.tolist()
        painter.drawPixmap(0, 0, shapes.far_unlit)
        self._draw_far_wall_lit(painter, [corners for box, corners in shapes.far if lit[box.index]])
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(_faded(self._palette.ring, 60))
        for fill in picture.fills:
            painter.drawPolygon(_polygon(fill))
        self._draw_lines(painter, picture.lines)
        if picture.panel is not None and picture.panel_size is not None:
            self._draw_panel(painter, _polygon(picture.panel), picture.panel_size)
        self._draw_lines(painter, picture.lines_in_front)
        self._draw_lines(painter, picture.marks)
        painter.drawPixmap(0, 0, shapes.near_unlit)
        self._draw_near_wall_lit(painter, [corners for box, corners in shapes.near if lit[box.index]])
        self._draw_axes(painter)

    def _far_wall_pen(self) -> QtGui.QPen:
        return QtGui.QPen(QtGui.QColor(self._palette.canvas), 0.8)

    def _draw_far_wall_unlit(
        self, painter: QtGui.QPainter, boxes: list[tuple[FlatBox, QtGui.QPolygonF]], end: list[QtGui.QPolygonF]
    ) -> None:
        p = self._palette
        shades = [QtGui.QBrush(_mixed(p.surface, p.plot_axis, 0.30 + 0.22 * i / SHADES)) for i in range(SHADES + 1)]
        painter.setPen(self._far_wall_pen())
        for box, corners in boxes:
            painter.setBrush(shades[box.shade])
            painter.drawPolygon(corners)
        painter.setBrush(shades[0])
        for side in end:
            painter.drawPolygon(side)

    def _draw_far_wall_lit(self, painter: QtGui.QPainter, boxes: list[QtGui.QPolygonF]) -> None:
        p = self._palette
        painter.setPen(self._far_wall_pen())
        painter.setBrush(QtGui.QBrush(_mixed(p.surface, p.ring, 0.75)))
        for corners in boxes:
            painter.drawPolygon(corners)

    def _draw_near_wall_unlit(
        self, painter: QtGui.QPainter, boxes: list[tuple[FlatBox, QtGui.QPolygonF]], end: list[QtGui.QPolygonF]
    ) -> None:
        p = self._palette
        painter.setPen(QtGui.QPen(_faded(p.plot_axis, 55), 0.9))
        painter.setBrush(QtGui.QBrush(_faded(p.plot_axis, 10)))
        for _, corners in boxes:
            painter.drawPolygon(corners)
        painter.setPen(QtGui.QPen(_faded(p.plot_axis, 70), 0.7))
        painter.setBrush(_faded(p.plot_axis, 40))
        for side in end:
            painter.drawPolygon(side)

    def _draw_near_wall_lit(self, painter: QtGui.QPainter, boxes: list[QtGui.QPolygonF]) -> None:
        p = self._palette
        painter.setPen(QtGui.QPen(_faded(p.ring, 150), 0.9))
        painter.setBrush(QtGui.QBrush(_faded(p.ring, 38)))
        for corners in boxes:
            painter.drawPolygon(corners)

    def _draw_lines(self, painter: QtGui.QPainter, lines: list[FlatLine]) -> None:
        p = self._palette
        pens = {
            Role.LOR: QtGui.QPen(_faded(p.ring, 150), 1.0),
            Role.OUTLINE: QtGui.QPen(QtGui.QColor(p.ring), 2.0),
            Role.MARKER: QtGui.QPen(QtGui.QColor(p.marker), 2.4),
            Role.TOF: QtGui.QPen(
                QtGui.QColor(p.marker), 7.0, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.FlatCap
            ),
        }  # flat: it ends where the bin does
        for line in lines:
            painter.setPen(pens[line.role])
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawPolyline(_polygon(line.points))
            if line.role is Role.MARKER:  # a dot on each of the two detectors
                painter.setPen(QtGui.QPen(QtGui.QColor(p.surface), 1.0))
                painter.setBrush(QtGui.QColor(p.marker))
                for x, y in line.points:
                    painter.drawEllipse(QtCore.QPointF(x, y), 4.0, 4.0)

    def _draw_panel(self, painter: QtGui.QPainter, corners: QtGui.QPolygonF, size: PanelSize) -> None:
        p = self._palette
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(_faded(p.surface, 235))
        painter.drawPolygon(corners)
        pixels = self._image_for_panel()
        if pixels is not None:
            texture = panel_texture(pixels.width(), pixels.height(), size, self.devicePixelRatioF())
            image = self._texture_of(pixels, QtCore.QSize(texture.columns, texture.rows))
            w, h = image.width(), image.height()
            source = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in ((0, 0), (w, 0), (w, h), (0, h))])
            transform = QtGui.QTransform.quadToQuad(source, corners)
            # seen edge on there is no transform, or one that cannot be inverted: only the outline is left
            if isinstance(transform, QtGui.QTransform) and transform.isInvertible():
                painter.save()
                painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, texture.smooth)
                painter.setTransform(transform, True)
                painter.drawImage(QtCore.QPointF(0, 0), image)
                painter.restore()
        painter.setPen(QtGui.QPen(QtGui.QColor(p.ring), 2.0))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawPolygon(corners)

    def _image_for_panel(self) -> QtGui.QImage | None:
        if self._scene is None or self._scene.panel is None or self._image is None:
            return None
        if self._panel_image is None and (pixels := panel_pixels(self._image, self._scene.panel)) is not None:
            height, width = pixels.shape[:2]
            # premultiplied: averages leave out the colour of transparent bins, and it is what Qt paints fastest. The
            # conversion also copies: the QImage must not point into the bytes, which go away
            self._panel_image = QtGui.QImage(
                pixels.tobytes(), width, height, 4 * width, QtGui.QImage.Format.Format_RGBA8888
            ).convertToFormat(QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        return self._panel_image

    def _texture_of(self, pixels: QtGui.QImage, size: QtCore.QSize) -> QtGui.QImage:
        """``pixels`` in ``size``: averaged in a direction that gets smaller, repeated in one that gets larger."""
        if self._texture is None or self._texture.size() != size:
            stretch, mode = QtCore.Qt.AspectRatioMode.IgnoreAspectRatio, QtCore.Qt.TransformationMode
            averaged = pixels.scaled(size.boundedTo(pixels.size()), stretch, mode.SmoothTransformation)
            self._texture = averaged.scaled(size, stretch, mode.FastTransformation)
        return self._texture

    def _draw_axes(self, painter: QtGui.QPainter) -> None:
        """Small x, y and z axes in the bottom left corner, turned like the scanner."""
        p = self._palette
        ox, oy = AXES_MARGIN, self.height() - AXES_MARGIN
        font = painter.font()
        font.setPixelSize(FONT_SIZE_SMALL)
        painter.setFont(font)
        for axis in draw_axes(self.camera, (ox, oy), AXES_LENGTH):
            painter.setPen(QtGui.QPen(QtGui.QColor(p.text_muted), 1.5))
            painter.drawLine(QtCore.QPointF(ox, oy), QtCore.QPointF(*axis.tip))
            painter.setPen(QtGui.QColor(p.text))
            box = QtCore.QRectF(0, 0, LETTER_BOX, LETTER_BOX)
            box.moveCenter(QtCore.QPointF(*axis.letter))
            painter.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, axis.name)
