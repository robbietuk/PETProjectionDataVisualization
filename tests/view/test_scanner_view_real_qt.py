# SPDX-License-Identifier: Apache-2.0
"""The 3D scanner view's widget, painted offscreen with real PySide6."""
import os
import sys

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from fakes import small_demo  # noqa: E402
from pet_projection_data_visualization.model import ProjDataset, SliceMode  # noqa: E402
from pet_projection_data_visualization.view.pane import coloured, colormap  # noqa: E402
from pet_projection_data_visualization.view.scanner_view import ScannerView  # noqa: E402
from pet_projection_data_visualization.view.theme import DARK, LIGHT  # noqa: E402
from pet_projection_data_visualization.viewmodel import (  # noqa: E402
    ALONG_AXIS, SIDE, Camera, ProjectionPaneViewModel, facing_view)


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


def view_of(vm, palette=DARK, size=(300, 260)):
    view = ScannerView(palette)
    view.resize(*size)
    view.set_scanner(vm.scanner_boxes)
    view.set_scene(vm.scanner_scene)
    if vm.slice_mode is SliceMode.VIEWGRAM:
        view.set_image(coloured(vm.image.data, vm.levels, colormap("viridis")))
    return view


def view_angle(vm):
    return vm.dataset.info.geometry.phi[vm.selection.view]


def pixels(view):
    image = view.grab().toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, :image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)


def has_colour(view, colour):
    wanted = QtGui.QColor(colour)
    return (np.abs(pixels(view) - [wanted.red(), wanted.green(), wanted.blue()]).sum(axis=2) < 12).any()


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("segment", [0, 1])
@pytest.mark.parametrize("mode", list(SliceMode))
def test_every_slice_type_paints(vm, palette, mode, segment):
    vm.set_slice_mode(mode)
    vm.set_value("segment", segment)
    vm.set_value("tangential", 3)
    vm.hover_at(1, 1)
    view = view_of(vm, palette)
    # a tangential slice near the edge or an oblique fan has outlines in the accent colour, like the others
    assert has_colour(view, palette.marker) and has_colour(view, palette.accent)


def test_the_viewgram_image_is_on_the_panel_the_right_way_round(vm):
    vm.set_slice_mode(SliceMode.VIEWGRAM)
    vm.hover_leave()
    view = view_of(vm)
    rows, columns = vm.image.data.shape
    image = np.zeros((rows, columns, 4), np.uint8)
    image[..., 3] = 255
    image[:rows // 2, :columns // 2] = (255, 0, 0, 255)               # low axial and tangential positions
    view.set_image(image)
    view.set_camera(facing_view(view_angle(vm)))
    seen = pixels(view)
    y, x = np.nonzero((seen[..., 0] > 200) & (seen[..., 1] < 60) & (seen[..., 2] < 60))
    corners = view.camera.project(vm.scanner_scene.panel.corners, view.width(), view.height(), vm.scanner_boxes.extent)
    distance = np.hypot(corners[:, 0] - x.mean(), corners[:, 1] - y.mean())
    assert distance.argmin() == 0                                     # corner 0: first s, first m


def send_key(view, key):
    QtWidgets.QApplication.sendEvent(view, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key,
                                                          QtCore.Qt.KeyboardModifier.NoModifier))


def send_mouse(view, kind, x, y, held=QtCore.Qt.MouseButton.LeftButton):
    button = QtCore.Qt.MouseButton.LeftButton
    at = QtCore.QPointF(x, y)
    QtWidgets.QApplication.sendEvent(view, QtGui.QMouseEvent(kind, at, view.mapToGlobal(at), button, held,
                                                            QtCore.Qt.KeyboardModifier.NoModifier))


def wheel(view, delta):
    event = QtGui.QWheelEvent(QtCore.QPointF(10, 10), QtCore.QPointF(10, 10), QtCore.QPoint(), QtCore.QPoint(0, delta),
                              QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                              QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    event.ignore()
    QtWidgets.QApplication.sendEvent(view, event)
    return event


def test_drag_wheel_keys_and_double_click_move_the_camera(vm):
    view, Key, Type = view_of(vm), QtCore.Qt.Key, QtCore.QEvent.Type
    send_mouse(view, Type.MouseMove, 50, 50, QtCore.Qt.MouseButton.NoButton)
    assert view.camera == Camera()                                    # moving without a button does nothing
    send_mouse(view, Type.MouseButtonPress, 100, 100)
    send_mouse(view, Type.MouseMove, 120, 110)
    assert view.camera == Camera(-62, 25)
    send_mouse(view, Type.MouseButtonRelease, 120, 110)
    send_mouse(view, Type.MouseMove, 150, 150)
    assert view.camera == Camera(-62, 25)
    wheel(view, 120)
    assert view.camera.zoom == pytest.approx(1.0015 ** 120)
    send_mouse(view, Type.MouseButtonDblClick, 100, 100)
    assert view.camera == Camera()
    for key, camera in ((Key.Key_Right, Camera(-57, 20)), (Key.Key_Left, Camera()), (Key.Key_Up, Camera(-52, 15)),
                        (Key.Key_Down, Camera()), (Key.Key_Plus, Camera(zoom=1.2)), (Key.Key_Minus, Camera()),
                        (Key.Key_Equal, Camera(zoom=1.2)), (Key.Key_Home, Camera())):
        send_key(view, key)
        assert (view.camera.azimuth, view.camera.elevation, view.camera.zoom) == pytest.approx(
            (camera.azimuth, camera.elevation, camera.zoom)), key


def test_dragging_right_moves_the_near_side_right(vm):
    """As if the scanner were turned by hand."""
    near = 100 * Camera().eye_direction()[None]
    before = Camera().project(near, 300, 260, 500)
    after = Camera().rotated(-5, 0).project(near, 300, 260, 500)      # what a drag to the right does
    assert after[0, 0] > before[0, 0]
    after = Camera().rotated(0, 5).project(near, 300, 260, 500)       # a drag down
    assert after[0, 1] > before[0, 1]


def test_the_wheel_event_is_accepted_so_the_column_does_not_scroll(vm):
    assert wheel(view_of(vm), 120).isAccepted()


def test_edge_on_panel_tiny_widget_and_full_zoom_do_not_fail(vm):
    vm.set_slice_mode(SliceMode.VIEWGRAM)
    for size in ((1, 1), (3, 200), (300, 260)):
        view = view_of(vm, size=size)
        view.setMinimumHeight(0)
        view.resize(*size)
        for camera in (ALONG_AXIS, SIDE, facing_view(view_angle(vm)), Camera(0, 89), Camera(40, -89),
                       Camera(zoom=5), Camera(zoom=0.5), facing_view(view_angle(vm) + np.pi / 2)):
            view.set_camera(camera)
            view.grab()


@pytest.mark.parametrize("value", [0.0, 7.0, np.nan])
def test_constant_and_nan_images_paint(vm, value):
    vm.set_slice_mode(SliceMode.VIEWGRAM)
    view = view_of(vm)
    image = coloured(np.full(vm.image.data.shape, value, np.float32), (value, value + 1e-3), colormap("viridis"))
    view.set_image(image)
    view.grab()
    assert (image[..., 3] == (0 if np.isnan(value) else 255)).all()


def test_colours_match_the_levels():
    data = np.array([[-5, 0, 10, 99, np.nan]], np.float32)
    pixels_ = coloured(data, (0.0, 10.0), colormap("grey"))[0]
    assert pixels_.tolist() == [[0, 0, 0, 255], [0, 0, 0, 255], [255, 255, 255, 255], [255, 255, 255, 255], [0, 0, 0, 0]]


def test_an_image_of_another_slice_is_not_drawn(vm):
    vm.set_slice_mode(SliceMode.VIEWGRAM)
    view = view_of(vm)
    view.set_image(np.full((1, 1, 4), 255, np.uint8))
    view.grab()


def test_no_scene_paints_an_empty_scanner(vm):
    view = view_of(vm)
    view.set_scene(None)
    assert not has_colour(view, DARK.marker) and len(np.unique(pixels(view).reshape(-1, 3), axis=0)) > 5
    view.set_scanner(None)
    view.grab()


def test_focus_is_visible_and_reached_by_click_and_tab(vm):
    view = view_of(vm)
    assert view.focusPolicy() == QtCore.Qt.FocusPolicy.StrongFocus
    assert view.accessibleName() and view.toolTip()
