# SPDX-License-Identifier: Apache-2.0
"""What the faster drawing of a step must not change (docs/UPDATE_SPEED.md), in real PySide6 + pyqtgraph,
offscreen: pictures that are kept from one paint to the next must not go stale, and a widget that says it
paints all of itself must do so."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from fakes import shifted_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.app import write_file
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.view.scanner_view import ScannerView
from pet_projection_data_visualization.view.theme import DARK, LIGHT
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import (
    SIDE,
    ImageType,
    LineMode,
    ProjectionPaneViewModel,
    ViewerViewModel,
)
from pet_projection_data_visualization.viewmodel.toolbar_axes import AxisRow

MAGENTA = (255, 0, 255)  # in no theme


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is, write_file=write_file)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    w.resize(1320, 840)
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.rail.open(None)
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.fixture
def vm(app: QtWidgets.QApplication):
    vm = ProjectionPaneViewModel()
    vm.show_dataset(ProjDataset(small_demo()))
    vm.hover_at(3, 2)
    return vm


def _rgb(image: QtGui.QImage) -> np.ndarray:
    image = image.convertToFormat(QtGui.QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, : image.width() * 3].reshape(image.height(), image.width(), 3).copy()


def _painted_over_magenta(widget: QtWidgets.QWidget) -> np.ndarray:
    """What ``widget`` paints by itself, without the background Qt would give it, on magenta."""
    picture = QtGui.QPixmap(widget.size())
    picture.fill(QtGui.QColor(*MAGENTA))
    widget.render(picture, QtCore.QPoint(), QtGui.QRegion(), QtWidgets.QWidget.RenderFlag.DrawChildren)
    return _rgb(picture.toImage())


def _scanner_view(vm: ProjectionPaneViewModel, palette=DARK, size=(300, 260)) -> ScannerView:
    view = ScannerView(palette)
    view.resize(*size)
    view.set_scanner(vm.scanner_boxes)
    view.set_scene(vm.scanner_scene)
    return view


# ---- widgets that paint all of themselves -------------------------------------------------------------------
@pytest.mark.parametrize("plot", [0, 1, 2], ids=["image area", "TOF plot", "line plot"])
def test_a_plot_that_says_it_paints_all_of_itself_leaves_no_pixel_out(win: ViewerWindow, app, plot):
    win.vm.pane.set_show_line_profile(True)
    win.vm.pane.set_show_scanner_view(True)
    app.processEvents()
    viewport = (win.pane.glw.viewport(), win.pane.tof_plot, win.pane.line_plot)[plot]
    assert viewport.isVisible() and viewport.testAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
    assert not (_painted_over_magenta(viewport) == MAGENTA).all(axis=2).any()


def test_the_theme_does_not_take_away_that_a_widget_paints_all_of_itself(win: ViewerWindow, app):
    """A style sheet takes the mark from every widget that it gives a see-through background."""
    win.vm.pane.set_show_line_profile(True)
    win.vm.pane.set_show_scanner_view(True)
    app.processEvents()
    opaque = QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent
    widgets = (win.pane.scanner_view, win.pane.tof_plot, win.pane.line_plot)
    assert all(widget.isVisible() and widget.testAttribute(opaque) for widget in widgets)
    for palette in (LIGHT, DARK):
        win.set_palette(palette)
        app.processEvents()
        assert all(widget.testAttribute(opaque) for widget in widgets)


@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_the_scanner_view_paints_all_of_itself_in_the_colour_of_its_card(vm, palette):
    view = _scanner_view(vm, palette)
    assert view.testAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)
    pixels = _painted_over_magenta(view)
    assert not (pixels == MAGENTA).all(axis=2).any()
    surface = QtGui.QColor(palette.surface)
    assert pixels[1, 1].tolist() == [surface.red(), surface.green(), surface.blue()]  # a corner: nothing drawn


def test_the_scanner_view_takes_the_colours_of_a_new_palette(vm):
    view = _scanner_view(vm, DARK)
    _painted_over_magenta(view)  # the walls are now kept as pictures, in dark colours
    view.set_palette(LIGHT)
    np.testing.assert_array_equal(_painted_over_magenta(view), _painted_over_magenta(_scanner_view(vm, LIGHT)))


# ---- the scanner's walls, kept as pictures -----------------------------------------------------------------
def test_the_kept_walls_are_used_again_for_another_slice_and_light_its_boxes(vm):
    vm.set_slice_mode(ImageType.SINOGRAM)
    vm.hover_leave()
    view = _scanner_view(vm)
    first = _painted_over_magenta(view)
    kept = view._wall_shapes
    assert kept is not None
    row = vm.dimension("axial")
    vm.set_value("axial", row.hi if row.value != row.hi else row.lo)
    view.set_scene(vm.scanner_scene)
    second = _painted_over_magenta(view)
    assert view._wall_shapes is kept  # not worked out or drawn again
    assert (first != second).any()  # other boxes are lit
    # and nothing of the slice before is left: a view that never showed it paints the same
    np.testing.assert_array_equal(second, _painted_over_magenta(_scanner_view(vm)))


@pytest.mark.parametrize("change", ["camera", "size", "scanner"])
def test_the_kept_walls_are_drawn_again_when_they_look_different(vm, change):
    view = _scanner_view(vm)
    _painted_over_magenta(view)
    kept = view._wall_shapes
    fresh = _scanner_view(vm)
    if change == "camera":
        view.set_camera(SIDE)
        fresh.set_camera(SIDE)
    elif change == "size":
        view.resize(340, 220)
        fresh.resize(340, 220)
    else:
        other = ProjectionPaneViewModel()
        other.show_dataset(ProjDataset(small_demo(num_views=20)))
        for each in (view, fresh):
            each.set_scanner(other.scanner_boxes)
            each.set_scene(other.scanner_scene)
    painted = _painted_over_magenta(view)
    assert view._wall_shapes is not kept
    np.testing.assert_array_equal(painted, _painted_over_magenta(fresh))


# ---- the image's axes, set only when they change -----------------------------------------------------------
def test_a_step_leaves_the_axes_of_the_image_alone(win: ViewerWindow, app, monkeypatch):
    pane = win.pane
    calls: list[str] = []
    monkeypatch.setattr(pane.plot, "setLabel", lambda axis, *a, **k: calls.append(axis))
    monkeypatch.setattr(pane.img, "setRect", lambda *a, **k: calls.append("rect"))
    before = _rgb(pane.glw.grab().toImage())
    row = win.vm.pane.dimension("axial")
    win.vm.pane.set_value("axial", row.value + 1 if row.value < row.hi else row.value - 1)
    app.processEvents()
    assert calls == []
    assert (before != _rgb(pane.glw.grab().toImage())).any()  # yet the picture is the new slice


def test_another_slice_type_gets_its_own_axes_and_place(win: ViewerWindow, app):
    pane, vm = win.pane, win.vm.pane
    for mode in (ImageType.VIEWGRAM, ImageType.SINOGRAM, ImageType.TANGENTIAL, ImageType.SINOGRAM):
        vm.set_slice_mode(mode)
        app.processEvents()
        image = need(vm.image)
        assert pane.plot.getAxis("bottom").labelText == image.col_label
        assert pane.plot.getAxis("left").labelText == image.row_label
        rect = pane.img.mapRectToParent(pane.img.boundingRect())
        assert (rect.x(), rect.y(), rect.width(), rect.height()) == (image.x0, image.y0, image.width, image.height)
        (x0, x1), (y0, y1) = pane.plot.getViewBox().viewRange()
        assert (x0, x1) == pytest.approx((image.x0, image.x1)) and sorted((y0, y1)) == pytest.approx(
            sorted((image.y0, image.y1))
        )


def test_a_data_set_of_another_size_gets_its_own_axes(win: ViewerWindow, app):
    win.vm.load(small_demo(num_tangential=11))
    app.processEvents()
    image = need(win.vm.pane.image)
    rect = win.pane.img.mapRectToParent(win.pane.img.boundingRect())
    assert (rect.x(), rect.width()) == (image.x0, image.width)
    assert win.pane.plot.getViewBox().viewRange()[0] == pytest.approx([image.x0, image.x1])


# ---- the curves, drawn as single lines ---------------------------------------------------------------------
def test_the_profile_curves_are_drawn_line_by_line_and_still_show_every_value(win: ViewerWindow, app):
    pane, vm = win.pane, win.vm.pane
    vm.set_show_line_profile(True)
    vm.set_line_mode(LineMode.ROW)
    vm.hover_at(3, 2)
    app.processEvents()
    profile = need(vm.line_profile)
    np.testing.assert_array_equal(pane.line_plot.curve[1], np.asarray(profile.y, dtype=float))
    pixels = _rgb(pane.line_plot.grab().toImage()).astype(int)
    assert (np.abs(pixels - pixels[2, 2]).sum(axis=2) > 60).any()  # a curve is there


def test_the_kept_walls_are_drawn_again_for_another_display_scale(vm, monkeypatch):
    view = _scanner_view(vm)
    _painted_over_magenta(view)
    kept = need(view._wall_shapes)
    assert (kept.far_unlit.width(), kept.far_unlit.height()) == (300, 260)
    monkeypatch.setattr(view, "devicePixelRatioF", lambda: 2.0)
    _painted_over_magenta(view)
    again = need(view._wall_shapes)
    assert again is not kept and again.ratio == 2.0
    assert (again.far_unlit.width(), again.far_unlit.height()) == (600, 520)
    assert again.near_unlit.devicePixelRatio() == 2.0


def test_slice_types_of_the_same_shape_still_get_their_own_axis_names(win: ViewerWindow, app):
    """A sinogram and a viewgram of this data set have as many rows and columns: only the names tell them apart."""
    win.vm.load(small_demo(num_views=8, axial_base=8))
    vm, pane = win.vm.pane, win.pane
    seen = {}
    for mode in (ImageType.SINOGRAM, ImageType.VIEWGRAM, ImageType.SINOGRAM):
        vm.set_slice_mode(mode)
        vm.set_value("segment", 0)
        app.processEvents()
        image = need(vm.image)
        seen[mode] = (image.data.shape, image.x0, image.y0, image.row_label)
        assert pane.plot.getAxis("left").labelText == image.row_label
        assert pane.plot.getAxis("bottom").labelText == image.col_label
    (shape, x0, y0, rows), (other_shape, other_x0, other_y0, other_rows) = seen.values()
    assert (shape, x0, y0) == (other_shape, other_x0, other_y0) and rows != other_rows  # what the test is about


def test_the_image_area_is_not_painted_twice_for_every_step_with_adaptive_levels(win: ViewerWindow, app):
    """The colour bar's range follows the slice. Settled only inside the paint, it asks for a second paint."""
    paints = []

    class Counter(QtCore.QObject):
        def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
            if event.type() == QtCore.QEvent.Type.Paint:
                paints.append(watched)
            return False

    counter = Counter()
    viewport = win.pane.glw.viewport()
    viewport.installEventFilter(counter)
    vm = win.vm.pane
    row = vm.dimension("axial")
    steps = [value for value in range(row.lo, row.hi + 1) if value != row.value][:6]
    levels = set()
    for value in steps:
        vm.set_value("axial", value)
        levels.add(vm.levels)
        app.processEvents()
    viewport.removeEventFilter(counter)
    assert len(levels) > 3  # the levels did follow the slices
    # once per step, and now and then a second time for a wider number on the colour bar; it was twice and more
    assert len(steps) <= len(paints) < 2 * len(steps)


def test_a_segment_with_other_bin_numbers_is_drawn_at_its_own_place(win: ViewerWindow, app):
    """Viewgrams of two segments can have the same shape and axis names, and other axial numbers."""
    win.vm.load(shifted_source())
    vm, pane = win.vm.pane, win.pane
    vm.set_slice_mode(ImageType.VIEWGRAM)
    places = set()
    for segment in (-1, 1, -1, 0):
        vm.set_value("segment", segment)
        app.processEvents()
        image = need(vm.image)
        rect = pane.img.mapRectToParent(pane.img.boundingRect())
        assert (rect.x(), rect.y(), rect.width(), rect.height()) == (image.x0, image.y0, image.width, image.height)
        assert sorted(pane.plot.getViewBox().viewRange()[1]) == pytest.approx(sorted((image.y0, image.y1)))
        places.add((image.data.shape, image.y0))
    assert len({shape for shape, _ in places}) < len(places)  # the same shape at more than one place


def test_the_mark_of_a_frozen_lor_is_only_an_item_to_paint_while_there_is_one(win: ViewerWindow, app):
    pane = win.vm.pane
    marker = win.pane.freeze_marker
    assert pane.frozen_at is None and not marker.isVisible()
    pane.toggle_freeze()
    app.processEvents()
    assert pane.frozen_at is not None and marker.isVisible()
    with win.pane.guides_hidden():  # an export hides it and shows it again
        assert not marker.isVisible()
    assert marker.isVisible()
    pane.release_freeze()
    app.processEvents()
    assert not marker.isVisible()


def test_a_step_leaves_the_texts_and_ranges_of_the_slider_rows_alone(win: ViewerWindow, app, monkeypatch):
    """Two of the three rows stay as they are when a slice is stepped, and the third only gets another value:
    no tooltip or name is set again, and no range, for which Qt would lay the window out again."""
    pane = win.vm.pane
    row = need(pane.dimension("axial"))
    told: list[str] = []
    for ctrl in win.dim_controls.values():
        for part in (ctrl._label, ctrl._spin, ctrl._slider, ctrl._prev, ctrl._next, ctrl._lowest, ctrl._highest):
            monkeypatch.setattr(part, "setToolTip", lambda text, told=told: told.append(text))
            monkeypatch.setattr(part, "setAccessibleName", lambda text, told=told: told.append(text))
        for end in (ctrl._lowest, ctrl._highest):
            monkeypatch.setattr(end, "setText", lambda text, told=told: told.append(text))
        monkeypatch.setattr(ctrl._spin, "setRange", lambda lo, hi, told=told: told.append(f"range {lo} {hi}"))
    for value in (row.lo + 1, row.lo + 2, row.lo + 1):
        pane.set_value("axial", value)
        app.processEvents()
        ctrl = win.dim_controls["axial"]
        assert (ctrl._slider.value(), ctrl._spin.value()) == (value, value)
    assert told == []


def test_a_slider_row_takes_another_name_or_range(win: ViewerWindow, app):
    ctrl = win.dim_controls["axial"]
    ctrl.show_row(AxisRow("axial", "Axial", 0, 9, 4, True, True, "", False))
    assert (
        ctrl._slider.toolTip() == ctrl._spin.toolTip() == "Axial: 0 – 9" and ctrl._prev.toolTip() == "Axial: previous"
    )
    assert (ctrl._spin.minimum(), ctrl._spin.maximum(), ctrl._slider.maximum()) == (0, 9, 9)
    ctrl.show_row(AxisRow("axial", "Axial", 0, 12, 4, True, True, "", False))
    assert ctrl._slider.toolTip() == "Axial: 0 – 12" and (ctrl._spin.maximum(), ctrl._slider.maximum()) == (12, 12)
    assert (ctrl._lowest.text(), ctrl._highest.text(), ctrl._highest.toolTip()) == ("0", "12", "Axial: 0 – 12")
    ctrl.show_row(AxisRow("axial", "View", 0, 12, 4, True, True, "", False))
    assert ctrl._label.text() == "View" and ctrl._next.accessibleName() == "View: next"
    assert ctrl._spin.accessibleName() == ctrl._slider.accessibleName() == "View"
