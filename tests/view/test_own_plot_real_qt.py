# SPDX-License-Identifier: Apache-2.0
"""The plot that the viewer draws itself (view/own_plot.py), in real PySide6, offscreen: what it paints and what
the mouse does to its axes."""

import math
import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from pet_projection_data_visualization.view.own_plot import OwnPlot
from pet_projection_data_visualization.view.theme import DARK, LIGHT, Palette

LEFT, CTRL = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.ControlModifier
OPAQUE = QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent
MAGENTA = (255, 0, 255)  # in no theme


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _colour(plot: OwnPlot, palette: Palette) -> None:
    plot.set_colours(
        surface=palette.surface,
        axis=palette.plot_axis,
        curve=palette.curve,
        overlay=palette.curve,
        marker=palette.marker,
    )


def _plot(app: QtWidgets.QApplication, fixed_x: bool = False, symbols: bool = False) -> OwnPlot:
    plot = OwnPlot(fixed_x=fixed_x, symbols=symbols)
    _colour(plot, DARK)
    plot.resize(320, 200)
    plot.show()
    app.processEvents()
    return plot


@pytest.fixture
def plot(app: QtWidgets.QApplication):
    made = _plot(app)
    made.set_curves([0, 1, 2, 3, 4], [0, 4, 1, 3, 2])
    yield made
    made.close()


@pytest.fixture
def tof(app: QtWidgets.QApplication):
    made = _plot(app, fixed_x=True, symbols=True)
    made.set_x_range(-0.5, 4.5)
    made.set_floor(0.0)
    made.set_curves([0, 1, 2, 3, 4], [0, 4, 1, 3, 2])
    yield made
    made.close()


def _rgb(plot: OwnPlot) -> np.ndarray:
    image = plot.grab().toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, : image.width() * 3].reshape(image.height(), image.width(), 3).astype(int)


def _has(pixels: np.ndarray, colour: str, within: int = 40) -> np.ndarray:
    """Where ``pixels`` are about ``colour``."""
    wanted = QtGui.QColor(colour)
    return np.abs(pixels - [wanted.red(), wanted.green(), wanted.blue()]).sum(axis=2) <= within


def _wheel(plot: OwnPlot, at: QtCore.QPointF, modifiers=CTRL, notches: int = 1) -> bool:
    event = QtGui.QWheelEvent(
        at,
        QtCore.QPointF(plot.mapToGlobal(at.toPoint())),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, 120 * notches),
        QtCore.Qt.MouseButton.NoButton,
        modifiers,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(plot, event)
    return event.isAccepted()


# ---- what it paints -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("palette", [DARK, LIGHT], ids=["dark", "light"])
def test_it_paints_all_of_itself_in_the_colours_it_was_given(app, plot: OwnPlot, palette):
    _colour(plot, palette)
    assert plot.testAttribute(OPAQUE)
    picture = QtGui.QPixmap(plot.size())
    picture.fill(QtGui.QColor(*MAGENTA))
    plot.render(picture, QtCore.QPoint(), QtGui.QRegion(), QtWidgets.QWidget.RenderFlag.DrawChildren)
    image = picture.toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    assert not (data[:, : image.width() * 3].reshape(image.height(), image.width(), 3) == MAGENTA).all(axis=2).any()
    pixels = _rgb(plot)
    assert _has(pixels[-3:, -3:], palette.surface, 0).all()  # a corner: nothing drawn there
    area = plot.curve_area().toAlignedRect()
    inside = pixels[area.top() : area.bottom(), area.left() + 2 : area.right()]
    assert _has(inside, palette.curve).sum() > 100  # the curve
    assert _has(pixels[:, : area.left()], palette.plot_axis, 120).sum() > 20  # numbers beside the axis
    assert plot.colour("curve") == QtGui.QColor(palette.curve)


def test_a_style_sheet_does_not_take_away_that_it_paints_all_of_itself(app):
    card = QtWidgets.QFrame()
    plot = OwnPlot(parent=card)
    card.setStyleSheet("QWidget { color: #123456; background: #202020; }")
    card.show()
    app.processEvents()
    assert plot.testAttribute(OPAQUE)
    card.setStyleSheet("QWidget { color: #654321; background: #f0f0f0; }")  # as a change of theme
    app.processEvents()
    assert plot.testAttribute(OPAQUE)
    card.close()


def test_the_curve_passes_through_every_value(plot: OwnPlot):
    pixels, colour = _rgb(plot), DARK.curve
    for x, y in zip(*plot.curve, strict=True):
        at = plot.place_of(float(x), float(y)).toPoint()
        assert _has(pixels[at.y() - 2 : at.y() + 3, at.x() - 2 : at.x() + 3], colour).any(), (x, y)


def test_a_value_that_is_no_number_leaves_a_gap_and_does_not_set_the_range(plot: OwnPlot):
    plot.set_curves([0, 1, 2, 3, 4], [1, 1, math.nan, 1, math.inf])
    (_, _), (lo, hi) = plot.view_range()
    assert lo < 1 < hi and math.isfinite(lo) and math.isfinite(hi)
    pixels = _rgb(plot)
    row = plot.place_of(0, 1).toPoint().y()

    def drawn(x: float) -> bool:
        column = plot.place_of(x, 1).toPoint().x()
        return bool(_has(pixels[row - 2 : row + 3, column - 1 : column + 2], DARK.curve).any())

    assert drawn(0.5) and not drawn(1.5) and not drawn(2.5) and not drawn(3.5)


def test_the_curves_under_the_main_one_are_drawn_and_fitted(plot: OwnPlot):
    plot.set_colours(overlay="#ff0000")
    plot.set_curves([0, 1, 2], [1, 1, 1], overlay=[[0, 0, 0], [9, 9, 9]])
    assert [y.tolist() for _, y in plot.overlay] == [[0, 0, 0], [9, 9, 9]]
    (_, _), (lo, hi) = plot.view_range()
    assert lo < 0 and hi > 9
    pixels = _rgb(plot)
    at = plot.place_of(1, 9).toPoint()
    assert _has(pixels[at.y() - 1 : at.y() + 2, at.x() - 1 : at.x() + 2], "#ff0000", 200).any()
    plot.set_curves([0, 1, 2], [1, 1, 1])
    assert plot.overlay == ()


def test_the_dots_the_marker_and_the_reference_line_are_drawn(tof: OwnPlot):
    tof.set_colours(marker="#ff0000")
    tof.set_marker(2)
    tof.set_reference(3.5)
    assert tof.marker == 2 and tof.reference == 3.5
    pixels = _rgb(tof)
    area = tof.curve_area().toAlignedRect()
    column = tof.place_of(2, 0).toPoint().x()
    assert (
        _has(pixels[area.top() + 2 : area.bottom() - 2, column : column + 1], "#ff0000").mean() > 0.6
    )  # upright, solid
    row = tof.place_of(0, 3.5).toPoint().y()
    share = _has(pixels[row : row + 1, area.left() + 2 : area.right() - 2], "#ff0000").mean()
    assert 0.2 < share < 0.9  # level, dashed
    dot = tof.place_of(1, 4).toPoint()
    assert _has(pixels[dot.y() - 3 : dot.y() + 4, dot.x() - 3 : dot.x() + 4], DARK.curve).sum() >= 20
    tof.set_marker(None)
    tof.set_reference(None)
    assert not _has(_rgb(tof), "#ff0000").any()


def test_a_reference_line_makes_room_for_itself_only_when_told_to(tof: OwnPlot):
    tof.set_reference(50.0)
    assert tof.view_range()[1][1] < 50
    tof.set_reference(50.0, fits=True)
    assert tof.view_range()[1][1] > 50


def test_the_names_of_the_axes_take_the_power_of_ten_of_their_numbers(plot: OwnPlot):
    plot.set_labels("tangential", "value")
    assert plot.labels == ("tangential", "value")
    before = _rgb(plot)
    plot.set_curves([0, 1], [0, 5e6])
    assert not np.array_equal(before, _rgb(plot))


def test_an_empty_plot_paints_its_axes_and_nothing_else(app):
    plot = _plot(app)
    pixels = _rgb(plot)
    assert not _has(pixels, DARK.curve, 10).any()
    assert plot.view_range() == ((0.0, 1.0), (0.0, 1.0))
    plot.close()


def test_it_asks_for_a_new_picture_only_when_something_changed(app, plot: OwnPlot):
    class Counting(QtCore.QObject):
        paints = 0

        def eventFilter(self, watched, event):
            self.paints += event.type() == QtCore.QEvent.Type.Paint
            return False

    watch = Counting()
    plot.installEventFilter(watch)
    plot.set_curves((), ())
    app.processEvents()
    watch.paints = 0
    for _ in range(3):  # a step without a profile
        plot.set_curves((), ())
        plot.set_marker(None)
        plot.set_reference(None)
        plot.set_labels(*plot.labels)
        app.processEvents()
    assert watch.paints == 0
    plot.set_marker(1.0)
    app.processEvents()
    assert watch.paints == 1


# ---- the mouse ----------------------------------------------------------------------------------------------
def test_the_axes_follow_the_curve_until_the_user_moves_them(plot: OwnPlot):
    assert plot.fits() == (True, True) and not plot.fit_button.isVisible()
    (x0, x1), (y0, y1) = plot.view_range()
    assert x0 < 0 and x1 > 4 and y0 < 0 and y1 > 4
    plot.set_curves([0, 10], [0, 100])
    assert plot.view_range()[0][1] > 10 and plot.view_range()[1][1] > 100


def test_the_wheel_alone_is_left_to_what_is_around_the_plot(plot: OwnPlot):
    before = plot.view_range()
    assert not _wheel(plot, plot.curve_area().center(), QtCore.Qt.KeyboardModifier.NoModifier)
    assert plot.view_range() == before and plot.fits() == (True, True)


def test_ctrl_and_the_wheel_zoom_around_the_cursor_and_the_zoom_stays(plot: OwnPlot):
    at = plot.place_of(1, 4)
    before = plot.view_range()
    assert _wheel(plot, at)
    (x0, x1), (y0, y1) = plot.view_range()
    assert x1 - x0 < before[0][1] - before[0][0] and y1 - y0 < before[1][1] - before[1][0]
    again = plot.place_of(1, 4)
    assert again.x() == pytest.approx(at.x(), abs=0.01) and again.y() == pytest.approx(at.y(), abs=0.01)
    assert plot.fits() == (False, False) and plot.fit_button.isVisible()
    plot.set_curves([0, 1, 2], [50, 60, 70])  # another profile: the zoom is the user's
    assert plot.view_range() == ((x0, x1), (y0, y1))
    _wheel(plot, at, notches=-1)
    assert plot.view_range()[0] == pytest.approx(before[0])


def test_a_drag_moves_the_curve_with_the_mouse(app, plot: OwnPlot):
    start = plot.curve_area().center().toPoint()
    value = plot.place_of(2, 1)
    QtTest.QTest.mousePress(plot, LEFT, pos=start)
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(30, -20))
    QtTest.QTest.mouseRelease(plot, LEFT, pos=start + QtCore.QPoint(30, -20))
    moved = plot.place_of(2, 1)
    assert moved.x() == pytest.approx(value.x() + 30, abs=0.01) and moved.y() == pytest.approx(value.y() - 20, abs=0.01)
    assert plot.fits() == (False, False)
    QtTest.QTest.mouseMove(plot, start)  # no button held: nothing moves
    assert plot.place_of(2, 1) == moved


@pytest.mark.parametrize("how", ["double click", "button"])
def test_a_double_click_or_the_button_fits_the_axes_again(plot: OwnPlot, how):
    fitted = plot.view_range()
    plot.zoom(3, plot.curve_area().center())
    assert plot.view_range() != fitted and plot.fit_button.isVisible()
    assert plot.rect().contains(plot.fit_button.geometry())
    if how == "button":
        QtTest.QTest.mouseClick(plot.fit_button, LEFT)
    else:
        QtTest.QTest.mouseDClick(plot, LEFT, pos=plot.curve_area().center().toPoint())
    assert [end for axis in plot.view_range() for end in axis] == pytest.approx(
        [end for axis in fitted for end in axis]
    )
    assert plot.fits() == (True, True)
    assert not plot.fit_button.isVisible()


def test_a_fixed_horizontal_axis_is_moved_by_nothing_but_its_range(tof: OwnPlot):
    assert tof.fits() == (False, True) and tof.view_range()[0] == (-0.5, 4.5)
    _wheel(tof, tof.curve_area().center(), notches=3)
    tof.pan(50, 10)
    tof.zoom_to(across=(1.0, 2.0))
    assert tof.view_range()[0] == (-0.5, 4.5)
    tof.set_curves([0, 1], [1, 2])  # fewer values: still all bins
    assert tof.view_range()[0] == (-0.5, 4.5)
    tof.fit()
    assert tof.fits() == (False, True) and not tof.fit_button.isVisible()
    tof.set_x_range(-3.5, 3.5)
    assert tof.view_range()[0] == (-3.5, 3.5)


def test_the_floor_holds_against_a_drag_and_the_wheel(tof: OwnPlot):
    assert tof.floor == 0.0 and tof.view_range()[1][0] == 0.0  # fitted: not below the floor either
    tof.pan(0, -500)
    assert tof.view_range()[1][0] == 0.0
    _wheel(tof, tof.curve_area().center(), notches=-20)
    assert tof.view_range()[1][0] == 0.0
    tof.set_floor(None)
    tof.pan(0, -500)
    assert tof.view_range()[1][0] < 0.0


def test_the_curves_keep_inside_the_axes_at_any_size(app, plot: OwnPlot):
    for width, height in ((120, 80), (640, 300), (40, 30)):
        plot.resize(width, height)
        app.processEvents()
        area = plot.curve_area()
        assert area.width() >= 1 and area.height() >= 1
        _rgb(plot)  # paints without an error
    assert plot.sizeHint().isValid()
