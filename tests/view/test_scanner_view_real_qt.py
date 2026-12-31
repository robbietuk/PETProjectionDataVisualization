# SPDX-License-Identifier: Apache-2.0
"""The 3D scanner view's widget, painted offscreen with real PySide6."""

import dataclasses
import os
import sys
from typing import cast

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from fakes import small_demo
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode
from pet_projection_data_visualization.view.colour_maps import colormap
from pet_projection_data_visualization.view.scanner_view import ScannerView
from pet_projection_data_visualization.view.theme import DARK, LIGHT
from pet_projection_data_visualization.viewmodel import (
    ALONG_AXIS,
    SIDE,
    Camera,
    ImageType,
    ProjectionPaneViewModel,
    Role,
    ScannerScene,
    facing_view,
)
from pet_projection_data_visualization.viewmodel.scanner_boxes import build_boxes
from pet_projection_data_visualization.viewmodel.scanner_picture import PanelSize, colour_image, draw_scanner
from pet_projection_data_visualization.viewmodel.scanner_scene import build_slice
from scanner_geometries import geometry


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture(autouse=True)
def paint_errors(app, monkeypatch):
    """An exception in ``paintEvent`` only reaches ``sys.excepthook``; make it fail the test."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda *exc: errors.append(exc))
    yield errors
    assert not errors


@pytest.fixture
def vm():
    vm = ProjectionPaneViewModel()
    vm.show_dataset(ProjDataset(small_demo()))
    vm.hover_at(3, 2)
    return vm


def coloured(data, levels, cmap):
    return colour_image(data, levels, cmap.getLookupTable(0.0, 1.0, 512, alpha=True))


def view_of(vm, palette=DARK, size=(300, 260)):
    view = ScannerView(palette)
    view.resize(*size)
    colours = view.palette()  # the card behind it, whatever theme an earlier test left in the application
    colours.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(palette.surface))
    view.setPalette(colours)
    view.set_scanner(vm.scanner_boxes)
    view.set_scene(vm.scanner_scene)
    if vm.slice_mode is ImageType.VIEWGRAM:
        view.set_image(coloured(vm.image.data, vm.levels, colormap("viridis")))
    return view


def view_angle(vm):
    return vm._dataset.info.geometry.phi[vm._selection.view]


def pixels(view):
    image = view.grab().toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, : image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)


def has_colour(view, colour):
    wanted = QtGui.QColor(colour)
    return (np.abs(pixels(view) - [wanted.red(), wanted.green(), wanted.blue()]).sum(axis=2) < 12).any()


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("segment", [0, 1])
@pytest.mark.parametrize("mode", list(ImageType))
def test_every_slice_type_paints(vm, palette, mode, segment):
    vm.set_slice_mode(mode)
    vm.set_value("segment", segment)
    vm.set_value("tangential", 3)
    vm.hover_at(1, 1)
    view = view_of(vm, palette)
    # a tangential slice near the edge or an oblique fan has outlines in the accent colour, like the others
    assert has_colour(view, palette.marker) and has_colour(view, palette.ring)


def test_the_viewgram_image_is_on_the_panel_the_right_way_round(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.hover_leave()
    view = view_of(vm)
    rows, columns = vm.image.data.shape
    image = np.zeros((rows, columns, 4), np.uint8)
    image[..., 3] = 255
    image[: rows // 2, : columns // 2] = (255, 0, 0, 255)  # low axial and tangential positions
    view.set_image(image)
    view.set_camera(facing_view(view_angle(vm)))
    seen = pixels(view)
    y, x = np.nonzero((seen[..., 0] > 200) & (seen[..., 1] < 60) & (seen[..., 2] < 60))
    corners = view.camera.project(vm.scanner_scene.panel.corners, view.width(), view.height(), vm.scanner_boxes.extent)
    distance = np.hypot(corners[:, 0] - x.mean(), corners[:, 1] - y.mean())
    assert distance.argmin() == 0  # corner 0: first s, first m


def send_key(view, key):
    QtWidgets.QApplication.sendEvent(
        view, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, QtCore.Qt.KeyboardModifier.NoModifier)
    )


def send_mouse(view, kind, x, y, held=QtCore.Qt.MouseButton.LeftButton, button=QtCore.Qt.MouseButton.LeftButton):
    at = QtCore.QPointF(x, y)
    QtWidgets.QApplication.sendEvent(
        view, QtGui.QMouseEvent(kind, at, view.mapToGlobal(at), button, held, QtCore.Qt.KeyboardModifier.NoModifier)
    )


def wheel(view, delta):
    event = QtGui.QWheelEvent(
        QtCore.QPointF(10, 10),
        QtCore.QPointF(10, 10),
        QtCore.QPoint(),
        QtCore.QPoint(0, delta),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    event.ignore()
    QtWidgets.QApplication.sendEvent(view, event)
    return event


def test_drag_wheel_keys_and_double_click_move_the_camera(vm):
    view, Key, Type = view_of(vm), QtCore.Qt.Key, QtCore.QEvent.Type
    send_mouse(view, Type.MouseMove, 50, 50, QtCore.Qt.MouseButton.NoButton)
    assert view.camera == Camera()  # moving without a button does nothing
    send_mouse(view, Type.MouseButtonPress, 100, 100)
    send_mouse(view, Type.MouseMove, 120, 110)
    assert view.camera == Camera(-62, 25)
    send_mouse(view, Type.MouseButtonRelease, 120, 110)
    send_mouse(view, Type.MouseMove, 150, 150)
    assert view.camera == Camera(-62, 25)
    wheel(view, 120)
    assert view.camera.zoom == pytest.approx(1.0015**120)
    send_mouse(view, Type.MouseButtonDblClick, 100, 100)
    assert view.camera == Camera()
    for key, camera in (
        (Key.Key_Right, Camera(-57, 20)),
        (Key.Key_Left, Camera()),
        (Key.Key_Up, Camera(-52, 15)),
        (Key.Key_Down, Camera()),
        (Key.Key_Plus, Camera(zoom=1.2)),
        (Key.Key_Minus, Camera()),
        (Key.Key_Equal, Camera(zoom=1.2)),
        (Key.Key_Home, Camera()),
    ):
        send_key(view, key)
        assert (view.camera.azimuth, view.camera.elevation, view.camera.zoom) == pytest.approx(
            (camera.azimuth, camera.elevation, camera.zoom)
        ), key


def test_a_key_the_view_does_not_use_is_left_to_others(vm):
    view = view_of(vm)
    for key in (QtCore.Qt.Key.Key_A, 0x0416):  # the second is Cyrillic: Qt has no name for it
        event = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, QtCore.Qt.KeyboardModifier.NoModifier)
        QtWidgets.QApplication.sendEvent(view, event)
        assert not event.isAccepted() and view.camera == Camera()


def test_dragging_right_moves_the_near_side_right(vm):
    """As if the scanner were turned by hand."""
    near = 100 * Camera().eye_direction()[None]
    before = Camera().project(near, 300, 260, 500)
    after = Camera().rotated(-5, 0).project(near, 300, 260, 500)  # what a drag to the right does
    assert after[0, 0] > before[0, 0]
    after = Camera().rotated(0, 5).project(near, 300, 260, 500)  # a drag down
    assert after[0, 1] > before[0, 1]


def test_the_wheel_event_is_accepted_so_the_column_does_not_scroll(vm):
    assert wheel(view_of(vm), 120).isAccepted()


def test_edge_on_panel_tiny_widget_and_full_zoom_do_not_fail(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    for size in ((1, 1), (3, 200), (300, 260)):
        view = view_of(vm, size=size)
        view.setMinimumHeight(0)
        view.resize(*size)
        for camera in (
            ALONG_AXIS,
            SIDE,
            facing_view(view_angle(vm)),
            Camera(0, 89),
            Camera(40, -89),
            Camera(zoom=5),
            Camera(zoom=0.5),
            facing_view(view_angle(vm) + np.pi / 2),
        ):
            view.set_camera(camera)
            view.grab()


@pytest.mark.parametrize("value", [0.0, 7.0, np.nan])
def test_constant_and_nan_images_paint(vm, value):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    view = view_of(vm)
    image = coloured(np.full(vm.image.data.shape, value, np.float32), (value, value + 1e-3), colormap("viridis"))
    view.set_image(image)
    view.grab()
    assert (image[..., 3] == (0 if np.isnan(value) else 255)).all()


def test_colours_match_the_levels():
    data = np.array([[-5, 0, 10, 99, np.nan]], np.float32)
    pixels_ = coloured(data, (0.0, 10.0), colormap("grey"))[0]
    assert pixels_.tolist() == [
        [0, 0, 0, 255],
        [0, 0, 0, 255],
        [255, 255, 255, 255],
        [255, 255, 255, 255],
        [0, 0, 0, 0],
    ]


def test_an_image_of_another_slice_is_not_drawn(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    view = view_of(vm)
    view.set_image(np.full((1, 1, 4), 255, np.uint8))
    view.grab()


def test_no_scene_paints_an_empty_scanner(vm):
    view = view_of(vm)
    view.set_scene(None)
    assert not has_colour(view, DARK.marker) and len(np.unique(pixels(view).reshape(-1, 3), axis=0)) > 5
    view.set_scanner(None)
    view.grab()


def test_focus_is_visible_and_reached_by_click_and_tab(vm, monkeypatch):
    view = view_of(vm)
    before = pixels(view)
    monkeypatch.setattr(view, "hasFocus", lambda: True)
    changed = np.argwhere((pixels(view) != before).any(axis=2))
    assert changed.min() <= 2 and changed[:, 0].max() >= view.height() - 3  # a ring around the whole view
    assert view.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
    assert view.accessibleName() and view.toolTip()


# ---- where things are drawn ---------------------------------------------------------------------------
def difference(a, b):
    return np.abs(a - b).sum(axis=2)


def on_screen(view, vm, points):
    return view.camera.project(np.atleast_2d(points), view.width(), view.height(), vm.scanner_boxes.extent)[:, :2]


def colour_at(image, at):
    return image[round(at[1]), round(at[0])]


def lit_only(vm, *lit):
    mask = np.zeros(len(vm.scanner_boxes), bool)
    mask[list(lit)] = True
    return ScannerScene((), (), None, mask)


def far_and_near(vm, camera):
    """A box on the far wall and one on the near wall, both seen squarely."""
    towards = vm.scanner_boxes.normals @ camera.eye_direction()
    return int(towards.argmin()), int(towards.argmax())


def test_a_lit_far_box_is_solid_and_a_near_one_faint(vm):
    view = view_of(vm)
    view.set_camera(SIDE)
    far, near = far_and_near(vm, SIDE)
    view.set_scene(lit_only(vm))
    dark = pixels(view)
    changes = []
    for box, face in ((far, vm.scanner_boxes.inner), (near, vm.scanner_boxes.outer)):
        view.set_scene(lit_only(vm, box))
        changed = difference(pixels(view), dark)
        at = on_screen(view, vm, face[box].mean(axis=0))[0]
        changes.append(int(colour_at(changed, at)))
        blueness = [int(colour_at(image, at) @ (-1, 0, 1)) for image in (pixels(view), dark)]
        assert blueness[0] > blueness[1]  # the accent colour, not the other way round
        outside = on_screen(view, vm, face[box])
        rows, columns = np.nonzero(changed > 12)
        assert (columns >= outside[:, 0].min() - 2).all() and (columns <= outside[:, 0].max() + 2).all()
        assert (rows >= outside[:, 1].min() - 2).all() and (rows <= outside[:, 1].max() + 2).all()
    assert changes[0] > 2 * changes[1] > 0


def test_both_walls_are_drawn(vm):
    view = view_of(vm)
    view.set_camera(SIDE)
    view.set_scene(None)
    seen = pixels(view)
    background = seen[2, -3]
    boxes = vm.scanner_boxes
    far, _ = far_and_near(vm, SIDE)
    assert np.abs(colour_at(seen, on_screen(view, vm, boxes.inner[far].mean(axis=0))[0]) - background).sum() > 60
    # above the far wall's top edge there is only the near wall, which is closer and so looks larger
    x, y = view.width() / 2, on_screen(view, vm, boxes.outer.reshape(-1, 3))[:, 1].min()
    assert np.abs(seen[round(y) - 1 : round(y) + 3, round(x) - 20 : round(x) + 20] - background).sum() > 60


def test_the_end_of_the_scanner_is_drawn_only_where_it_can_be_seen(vm):
    vm.show_dataset(ProjDataset(small_demo(axial_base=60)))  # long: its two ends look different in size
    view = view_of(vm)
    view.set_scene(None)
    boxes = vm.scanner_boxes
    rim = (boxes.inner[boxes.cells - 1, 2:] + boxes.outer[boxes.cells - 1, 2:]).mean(axis=0) / 2  # at the bed's end
    for camera, at in ((ALONG_AXIS, rim), (Camera(180, 0), rim * (1, 1, -1))):
        view.set_camera(camera)
        seen = pixels(view)
        assert np.abs(colour_at(seen, on_screen(view, vm, at)[0]) - seen[2, -3]).sum() > 20
    view.set_camera(SIDE)  # neither: left and right look the same
    seen = pixels(view)[: view.height() - 60]  # without the axes in the corner
    assert (difference(seen, seen[:, ::-1]) > 60).mean() < 0.002


def test_lors_pass_in_front_of_the_viewgram_only_on_the_near_side(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.hover_leave()
    whole = vm.scanner_scene
    view = view_of(vm)
    view.set_image(np.full((*vm.image.data.shape, 4), (255, 0, 0, 255), np.uint8))
    for turn, front in ((0.5, 1), (0.5 + np.pi, -1)):
        view.set_camera(facing_view(view_angle(vm) + turn))
        assert np.sign(view.camera.eye_direction() @ whole.panel.normal) == front
        view.set_scene(dataclasses.replace(whole, lines=()))
        bare = pixels(view)
        panel = (bare[..., 0] > 200) & (bare[..., 1] < 60)  # without its outline
        assert panel.sum() > 200
        for side in (-1, 1):
            view.set_scene(dataclasses.replace(whole, lines=tuple(x for x in whole.lines if x.side == side)))
            assert (difference(pixels(view), bare)[panel] > 40).any() == (side == front)


@pytest.mark.parametrize(
    ("mode", "segment", "part"),
    [
        (ImageType.SINOGRAM, 0, "fills"),
        (ImageType.SINOGRAM, 0, Role.OUTLINE),
        (ImageType.SINOGRAM, 1, Role.LOR),
        (ImageType.SINOGRAM, 1, Role.OUTLINE),
        (ImageType.VIEWGRAM, 0, Role.LOR),
        (ImageType.TANGENTIAL, 0, Role.LOR),
        (ImageType.TANGENTIAL, 0, Role.OUTLINE),
    ],
)
def test_every_part_of_a_slice_is_drawn(vm, mode, segment, part):
    vm.set_slice_mode(mode)
    vm.set_value("segment", segment)
    vm.set_value("tangential", 3)
    vm.hover_leave()
    view, whole = view_of(vm), vm.scanner_scene
    before = pixels(view)
    view.set_scene(
        dataclasses.replace(whole, fills=())
        if part == "fills"
        else dataclasses.replace(whole, lines=tuple(x for x in whole.lines if x.role is not part))
    )
    assert (difference(pixels(view), before) > 30).sum() > 20


def test_the_marker_has_dots_and_is_thicker_where_the_tof_bin_is(vm):
    view = view_of(vm)
    view.set_camera(ALONG_AXIS)
    scene = vm.scanner_scene
    (line,), (part,) = ([x.points for x in scene.lines if x.role is role] for role in (Role.MARKER, Role.TOF))
    seen, marker = pixels(view), QtGui.QColor(DARK.marker)
    a, b = on_screen(view, vm, line)
    across = np.array([a[1] - b[1], b[0] - a[0]]) / np.hypot(*(b - a))

    def width(at):
        steps = [colour_at(seen, at + d * across) for d in np.arange(-8, 8.1, 0.5)]
        return sum(np.abs(c - [marker.red(), marker.green(), marker.blue()]).sum() < 60 for c in steps) / 2

    in_part = on_screen(view, vm, part.mean(axis=0))[0]
    ends = on_screen(view, vm, part)
    free = max((a, b), key=lambda end: np.linalg.norm(ends - end, axis=1).min())
    thin = (free + min(ends, key=lambda end: np.linalg.norm(end - free))) / 2  # between the part and a detector
    assert width(in_part) > width(thin) + 2 and width(a) > width(thin) + 2 and width(b) > width(thin) + 2


def test_the_axes_in_the_corner_are_named_and_turned_like_the_scanner(vm):
    view, texts = view_of(vm), {}

    class Recorder:
        def __getattr__(self, name):
            return lambda *args: QtGui.QFont() if name == "font" else None

        def drawText(self, where, _flags, text):
            texts[text] = (where.center().x(), where.center().y())

    view.set_camera(ALONG_AXIS)  # from the bed: x right, y down, z to the eye
    view._draw_axes(cast(QtGui.QPainter, Recorder()))
    assert texts["x"][0] > texts["z"][0] + 10 and texts["x"][1] == pytest.approx(texts["z"][1])
    assert texts["y"][1] > texts["z"][1] + 10 and texts["y"][0] == pytest.approx(texts["z"][0])


@pytest.mark.parametrize(
    "camera", [ALONG_AXIS, SIDE, Camera(), Camera(90, 0), Camera(180, 0), Camera(-52, -89), Camera(135, 45)]
)
def test_the_letters_of_the_axes_are_drawn_whole(vm, camera):
    view, boxes = view_of(vm), []

    class Recorder:
        def __getattr__(self, name):
            return lambda *args: QtGui.QFont() if name == "font" else None

        def drawText(self, where, _flags, _text):
            boxes.append(where)

    view.set_camera(camera)
    view._draw_axes(cast(QtGui.QPainter, Recorder()))
    assert len(boxes) == 3 and all(QtCore.QRectF(view.rect()).contains(box) for box in boxes)


def panel_view(columns, rows=64):
    """A viewgram with ``columns`` tangential positions, seen from the side of the scanner, and its colours."""
    g = geometry(detectors=512, rings=rows, spacing=200 / rows, s=tuple(np.linspace(-60, 60, columns)))
    boxes = build_boxes(g)
    sel = Selection(0, 0, 0, 0, 0, slice_mode=SliceMode.VIEWGRAM)
    view = ScannerView(DARK)
    view.resize(300, 260)
    view.set_scanner(boxes)
    view.set_scene(dataclasses.replace(build_slice(g, boxes, sel), lines=()))
    image = np.zeros((rows, columns, 4), np.uint8)
    image[..., 3] = 255
    return view, image


@pytest.mark.parametrize("turn", [0, 1, 20])
def test_a_narrow_line_is_seen_wherever_it_is_on_a_shrunk_panel(app, turn):
    view, image = panel_view(344)
    view.set_camera(dataclasses.replace(facing_view(0.0).rotated(0, 25 + turn), zoom=1))
    view.set_image(image)
    dark, seen = pixels(view), []
    for column in range(100, 117):
        with_line = image.copy()
        with_line[:, column, :3] = 255
        view.set_image(with_line)
        seen.append(difference(pixels(view), dark).sum())
    assert min(seen) > 0.5 * max(seen) > 0


@pytest.mark.parametrize(
    ("columns", "size", "ratio", "camera"),
    [
        (344, (700, 600), 2.0, facing_view(0.0).rotated(0, 40)),
        (344, (1500, 950), 1.0, facing_view(0.0).rotated(0, 18)),
        (40, (380, 340), 1.0, Camera(0, -35)),  # here the far rows are the narrow ones
    ],
)
def test_no_line_is_missing_where_a_tilted_panel_has_about_a_pixel_per_bin(app, columns, size, ratio, camera):
    """Its near side is enlarged and its far side is shrunk. Only the panel is painted, as nothing else changes."""
    view, image = panel_view(columns, rows=127)
    view.resize(*size)
    view.devicePixelRatioF = lambda: ratio
    assert view._boxes is not None
    drawn = draw_scanner(view._boxes, view._scene, camera, *size)
    assert drawn.panel is not None and drawn.panel_size is not None
    corners = QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in drawn.panel])
    screen = QtCore.QRect(QtCore.QPoint(), QtCore.QSize(*size))
    part = (corners.boundingRect().toAlignedRect() & screen).adjusted(-1, -1, 1, 1)

    def painted(pixels_):
        view.set_image(pixels_)
        picture = QtGui.QImage(part.size() * ratio, QtGui.QImage.Format.Format_RGB32)
        picture.setDevicePixelRatio(ratio)
        picture.fill(0)
        painter = QtGui.QPainter(picture)
        painter.translate(-part.topLeft())
        view._draw_panel(painter, corners, drawn.panel_size)
        painter.end()
        return np.frombuffer(picture.constBits(), np.uint8).astype(int)

    dark, missing = painted(image), []
    across_rows = columns < 127
    bins = 127 if across_rows else columns
    for i in range(5, bins - 5):  # the outline covers the outermost
        with_line = image.copy()
        with_line[i if across_rows else (slice(None), i)] = 255
        if np.abs(painted(with_line) - dark).max() < 15:
            missing.append(i)
    assert not missing


def test_transparent_bins_do_not_darken_their_neighbours_when_shrunk(app):
    view, image = panel_view(344)
    image[...] = 255
    image[:, ::3] = 0  # as colour_image has NaN
    view.set_image(image)
    base = view._image_for_panel()
    assert base is not None
    colour = view._texture_of(base, QtCore.QSize(100, 64)).pixelColor(50, 30)
    assert 100 < colour.alpha() < 230 and min(colour.red(), colour.green(), colour.blue()) > 250


def test_a_texture_is_kept_while_its_size_stays(app):
    view, image = panel_view(344)
    view.set_image(image)
    view.grab()
    texture = view._texture
    assert texture is not None
    view.set_camera(view.camera.rotated(0.01, 0))
    view.grab()
    assert view._texture is texture
    view.set_image(image)
    view.grab()
    assert view._texture is not texture


def test_a_screen_with_smaller_pixels_gets_a_finer_texture(app, monkeypatch):
    view, image = panel_view(344)
    view.set_image(image)
    view.set_camera(facing_view(0.0))
    view.grab()
    before = view._texture
    monkeypatch.setattr(view, "devicePixelRatioF", lambda: 2.0)
    view.grab()
    assert before is not None and view._texture is not None and view._texture.width() > 1.6 * before.width()


def test_rows_keep_their_edges_when_only_the_columns_are_shrunk(app):
    view, image = panel_view(344, rows=8)
    image[::2, :, :3] = 255
    view.set_image(image)
    view.set_camera(facing_view(0.0))
    assert view._scene is not None and view._scene.panel is not None and view._boxes is not None
    corners = view.camera.project(view._scene.panel.corners, 300, 260, view._boxes.extent)[:, :2]
    view._boxes = None  # nothing in front of the panel
    painted = QtGui.QImage(300, 260, QtGui.QImage.Format.Format_RGB32)
    painter = QtGui.QPainter(painted)
    size = float(np.hypot(*(corners[1] - corners[0]))), float(np.hypot(*(corners[3] - corners[0])))
    assert size[0] < 344 and size[1] > 8 * 4
    view._draw_panel(
        painter, QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in corners.tolist()]), PanelSize(size, size)
    )
    painter.end()
    middle, along = corners.mean(axis=0), corners[3] - corners[0]
    line = [painted.pixelColor(*(int(x) for x in middle + t * along)).red() for t in np.linspace(-0.45, 0.45, 90)]
    assert np.mean([v < 40 or v > 215 for v in line]) > 0.75


def test_enlarged_bins_keep_their_edges(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    view = view_of(vm)
    image = np.zeros((*vm.image.data.shape, 4), np.uint8)
    image[..., 3] = 255
    image[:, ::2, :3] = 255
    view.set_image(image)
    view.set_scene(dataclasses.replace(vm.scanner_scene, lines=()))
    view.set_camera(dataclasses.replace(facing_view(view_angle(vm)), zoom=5))
    corners = on_screen(view, vm, vm.scanner_scene.panel.corners)
    (a, b), middle = corners[:2], corners.mean(axis=0)  # along the tangential positions
    line = [colour_at(pixels(view), middle + t * (b - a)).sum() for t in np.linspace(-0.45, 0.45, 60)]
    assert np.mean([v < 150 or v > 650 for v in line]) > 0.85  # black or white, hardly any grey


# ---- the mouse ----------------------------------------------------------------------------------------
def test_a_new_image_replaces_the_one_on_the_panel(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    view = view_of(vm)
    before = pixels(view)
    view.set_image(np.full((*vm.image.data.shape, 4), 255, np.uint8))
    assert (difference(pixels(view), before) > 60).sum() > 100


def test_only_the_left_button_drags_and_resets(vm):
    view, Type, right = view_of(vm), QtCore.QEvent.Type, QtCore.Qt.MouseButton.RightButton
    view.set_camera(ALONG_AXIS)
    send_mouse(view, Type.MouseButtonDblClick, 9, 9, right, right)
    assert view.camera == ALONG_AXIS
    send_mouse(view, Type.MouseButtonPress, 100, 100)
    send_mouse(view, Type.MouseButtonRelease, 100, 100, button=right)
    send_mouse(view, Type.MouseMove, 110, 100)
    assert view.camera != ALONG_AXIS  # the drag goes on


def test_hiding_the_view_ends_a_drag(vm):
    view, Type = view_of(vm), QtCore.QEvent.Type
    view.show()
    send_mouse(view, Type.MouseButtonPress, 100, 100)
    view.hide()
    view.show()
    camera = view.camera
    send_mouse(view, Type.MouseMove, 150, 100, QtCore.Qt.MouseButton.NoButton)
    assert view.camera == camera
    view.hide()


def test_a_view_that_was_scrolled_under_the_cursor_leaves_the_wheel_to_the_column(vm):
    view = view_of(vm)
    here = QtCore.QPointF(10, 10)  # where ``wheel`` puts the cursor
    QtWidgets.QApplication.sendEvent(view, QtGui.QEnterEvent(here, here, here))
    assert not wheel(view, 120).isAccepted() and view.camera == Camera()
    QtWidgets.QApplication.sendEvent(view, QtGui.QEnterEvent(here, here, here + QtCore.QPointF(3, 0)))
    assert wheel(view, 120).isAccepted() and view.camera.zoom > 1  # the cursor moved over the view
