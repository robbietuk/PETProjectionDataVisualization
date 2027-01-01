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

from pet_projection_data_visualization.view.own_plot import _X_PER_LABEL as X_PER_LABEL
from pet_projection_data_visualization.view.own_plot import _Y_PER_LABEL as Y_PER_LABEL
from pet_projection_data_visualization.view.own_plot import OwnPlot
from pet_projection_data_visualization.view.theme import DARK, LIGHT, Palette
from pet_projection_data_visualization.viewmodel import plot_frame as frame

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
    card.setStyleSheet("QWidget { background-color: transparent; }")  # as the theme has it: that takes the mark away
    card.show()
    app.processEvents()
    assert plot.testAttribute(OPAQUE)
    card.setStyleSheet("QWidget { background-color: transparent; color: #654321; }")  # as a change of theme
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
    assert plot.labels == ("tangential", "value") and plot.axis_names() == ("tangential", "value")
    plot.set_curves([0, 1], [0, 5e6])
    assert plot.axis_names() == ("tangential", "value (x1e+06)")
    plot.set_curves([0, 5e6], [0, 1])
    assert plot.axis_names() == ("tangential (x1e+06)", "value")


def _axis_pixels(plot: OwnPlot) -> np.ndarray:
    return _has(_rgb(plot), DARK.plot_axis, 150)


def test_the_names_of_the_axes_are_written_at_the_left_and_the_bottom_edge(plot: OwnPlot):
    line = plot.fontMetrics().height()
    plot.set_labels("", "")
    bare, without = _axis_pixels(plot), plot.curve_area()
    assert not bare[:, :line].any()
    plot.set_labels("tangential", "value")
    named = _axis_pixels(plot)
    assert named[:, :line].sum() > 20 and named[-line - 2 :, :].sum() > 20
    assert plot.curve_area().bottom() <= without.bottom() - line  # the name under the numbers has its own line


def test_the_name_of_the_left_axis_is_whole_in_a_plot_too_low_for_it(app, plot: OwnPlot):
    """Beside the image a profile plot is 76 pixels high: less room for the curve than "counts" is long."""
    line = plot.fontMetrics().height()
    plot.set_labels("TOF bin", "counts")
    tall = _axis_pixels(plot)[:, :line].sum()
    plot.resize(320, 76)
    app.processEvents()
    assert plot.curve_area().height() < plot.fontMetrics().horizontalAdvance("counts")
    assert _axis_pixels(plot)[:, :line].sum() == tall


def test_every_number_stands_beside_its_tick(plot: OwnPlot):
    plot.set_labels("", "")
    plot.set_curves([0, 1, 2, 3], [0.0, 0.5, 1.0, 0.25])
    area, line = plot.curve_area().toAlignedRect(), plot.fontMetrics().height()
    text = _axis_pixels(plot)[:, : area.left() - 8]  # left of the ticks: only the numbers
    rows = {int(row) for row in np.flatnonzero(text.any(axis=1))}
    numbered = [tick.value for tick in frame.axis(plot.view_range()[1], area.height(), Y_PER_LABEL).ticks if tick.text]
    assert len(numbered) >= 3
    ticks = [plot.place_of(0, value).toPoint().y() for value in numbered]
    assert rows and all(any(abs(row - tick) <= line // 2 + 1 for tick in ticks) for row in rows)
    assert all(any(abs(row - tick) <= 2 for row in rows) for tick in ticks)
    under = _axis_pixels(plot)[area.bottom() + 9 :, :]  # under the ticks
    columns = {int(column) for column in np.flatnonzero(under.any(axis=0))}
    numbered = [tick.value for tick in frame.axis(plot.view_range()[0], area.width(), X_PER_LABEL).ticks if tick.text]
    marks = [plot.place_of(value, 0).toPoint().x() for value in numbered]
    assert columns and all(any(abs(column - mark) <= 12 for mark in marks) for column in columns)
    assert all(any(abs(column - mark) <= 2 for column in columns) for mark in marks)


@pytest.mark.parametrize(
    "values",
    [[1000001.0, 1000014.0], [-0.25, 0.75], [0.0, 0.025], [100.2, 100.9], [0.0, 62000.0], [-128.11, -128.08]],
    ids=str,
)
def test_long_numbers_get_the_room_they_need_beside_the_axis(app, plot: OwnPlot, values):
    plot.set_labels("tangential", "value")
    narrow = plot.curve_area().toAlignedRect().left()
    plot.set_curves([0, 1], values)
    line, area = plot.fontMetrics().height(), plot.curve_area().toAlignedRect()
    pixels = _axis_pixels(plot)
    between = pixels[: area.bottom() - 30, line + 1 : line + 4]  # between the name of the axis and its numbers
    assert not pixels[:, 0].any() and not between.any()  # nothing is cut off at the edge or runs into the name
    assert area.left() <= plot.width() // 2
    if values[0] == 1000001.0:
        assert area.left() > narrow + 20
    plot.set_curves([0, 1], [0, 1])
    assert plot.curve_area().toAlignedRect().left() == narrow  # and gives the room back


def test_the_curves_are_cut_off_at_the_axes(plot: OwnPlot):
    plot.set_labels("", "")
    plot.set_colours(curve="#ff0000", axis="#888888")
    plot.set_curves([0, 1, 2, 3, 4], [0, 100, -100, 100, 0])
    plot.zoom_to(across=(1.0, 3.0), up=(-1.0, 1.0))  # the curve runs out of the plot on all sides
    red, area = _has(_rgb(plot), "#ff0000", 120), plot.curve_area().toAlignedRect()
    assert red[area.top() + 1 : area.bottom(), area.left() + 1 : area.right()].any()
    red[area.top() : area.bottom() + 1, area.left() : area.right() + 1] = False
    assert not red.any()


def test_an_empty_plot_paints_its_axes_and_nothing_else(app):
    plot = _plot(app)
    pixels = _rgb(plot)
    assert not _has(pixels, DARK.curve, 10).any()
    assert plot.view_range() == ((0.0, 1.0), (0.0, 1.0))
    plot.close()


class _Paints(QtCore.QObject):
    """Counts the paint events of what it is installed on."""

    count = 0

    def eventFilter(self, watched, event):
        self.count += event.type() == QtCore.QEvent.Type.Paint
        return False


def test_it_asks_for_a_new_picture_only_when_something_changed(app, plot: OwnPlot):
    watch = _Paints()
    plot.installEventFilter(watch)
    plot.set_curves((), ())
    app.processEvents()
    watch.count = 0
    for _ in range(3):  # a step without a profile
        plot.set_curves((), ())
        plot.set_marker(None)
        plot.set_reference(None)
        plot.set_labels(*plot.labels)
        app.processEvents()
    assert watch.count == 0


@pytest.mark.parametrize(
    "change",
    [
        lambda plot: plot.set_curves([0, 1], [2, 3]),
        lambda plot: plot.set_curves([0, 1], [2, 3], overlay=[[1, 1]]),
        lambda plot: plot.set_marker(1.0),
        lambda plot: plot.set_reference(2.0),
        lambda plot: plot.set_reference(2.0, fits=True),
        lambda plot: plot.set_x_range(0.0, 9.0),
        lambda plot: plot.set_labels("a", "b"),
        lambda plot: plot.set_colours(curve="#010203"),
        lambda plot: plot.zoom_to(up=(0.0, 2.0)),
        lambda plot: plot.fit(),
    ],
    ids=["curve", "overlay", "marker", "reference", "reference fits", "x range", "labels", "colours", "zoom", "fit"],
)
def test_every_change_asks_for_a_new_picture(app, plot: OwnPlot, change):
    app.processEvents()
    watch = _Paints()
    plot.installEventFilter(watch)
    change(plot)
    app.processEvents()
    assert watch.count >= 1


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


def test_a_click_that_slips_a_pixel_is_not_a_drag(plot: OwnPlot):
    fitted, at = plot.view_range(), plot.curve_area().center().toPoint()
    QtTest.QTest.mousePress(plot, LEFT, pos=at)
    QtTest.QTest.mouseMove(plot, at + QtCore.QPoint(1, 1))
    QtTest.QTest.mouseRelease(plot, LEFT, pos=at + QtCore.QPoint(1, 1))
    assert plot.view_range() == fitted and plot.fits() == (True, True) and not plot.fit_button.isVisible()
    plot.set_curves([0, 1], [0, 400])  # so the next curve is still followed
    assert plot.view_range()[1][1] > 400


def test_a_drag_goes_on_in_small_steps_and_ends_only_with_the_left_button(plot: OwnPlot):
    at, far = plot.curve_area().center().toPoint(), QtWidgets.QApplication.startDragDistance() + 5
    before = plot.place_of(2, 1)
    QtTest.QTest.mousePress(plot, LEFT, pos=at)
    QtTest.QTest.mouseMove(plot, at + QtCore.QPoint(far, 0))
    QtTest.QTest.mouseMove(plot, at + QtCore.QPoint(far + 1, 0))  # one pixel on: still the drag
    assert plot.place_of(2, 1).x() == pytest.approx(before.x() + far + 1, abs=0.01)
    release = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseButtonRelease,
        QtCore.QPointF(at),
        QtCore.QPointF(plot.mapToGlobal(at)),
        QtCore.Qt.MouseButton.RightButton,
        LEFT,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(plot, release)  # the other button, pressed and released on the way
    move = QtGui.QMouseEvent(
        QtCore.QEvent.Type.MouseMove,
        QtCore.QPointF(at + QtCore.QPoint(far + 11, 0)),
        QtCore.QPointF(plot.mapToGlobal(at + QtCore.QPoint(far + 11, 0))),
        QtCore.Qt.MouseButton.NoButton,
        LEFT,
        QtCore.Qt.KeyboardModifier.NoModifier,
    )
    QtWidgets.QApplication.sendEvent(plot, move)
    assert plot.place_of(2, 1).x() == pytest.approx(before.x() + far + 11, abs=0.01)
    QtTest.QTest.mouseRelease(plot, LEFT, pos=at)


def test_ctrl_and_the_wheel_over_an_axis_zoom_that_axis_only(plot: OwnPlot):
    area, before = plot.curve_area(), plot.view_range()
    _wheel(plot, QtCore.QPointF(area.left() - 10, area.center().y()))
    assert plot.view_range()[0] == before[0] and plot.view_range()[1] != before[1]
    assert plot.fits() == (True, False)  # the other axis goes on following the curve
    plot.set_curves([0, 40], [0, 4])
    assert plot.view_range()[0][1] > 40
    plot.fit()
    before = plot.view_range()
    _wheel(plot, QtCore.QPointF(area.center().x(), area.bottom() + 10))
    assert plot.view_range()[0] != before[0] and plot.view_range()[1] == before[1]
    assert plot.fits() == (False, True)


def test_a_sideways_scroll_with_ctrl_changes_nothing(plot: OwnPlot):
    at, before = plot.curve_area().center(), plot.view_range()
    event = QtGui.QWheelEvent(
        at,
        QtCore.QPointF(plot.mapToGlobal(at.toPoint())),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(120, 0),
        QtCore.Qt.MouseButton.NoButton,
        CTRL,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(plot, event)
    assert not event.isAccepted() and plot.view_range() == before
    assert plot.fits() == (True, True) and not plot.fit_button.isVisible()


@pytest.mark.parametrize(
    "spoil",
    [
        lambda plot: plot.set_x_range(3.0, 3.0),
        lambda plot: plot.zoom_to(up=(1.0, 1.0)),
        lambda plot: plot.set_curves([0, 1, 2], [0, 5e-324, 1e-323]),
        lambda plot: plot.set_curves([0, 1, 2], [1.7e308, -1.7e308, 0]),
        lambda plot: plot.zoom(-5000, plot.curve_area().center()),
        lambda plot: plot.zoom(5000, plot.curve_area().center()),
        lambda plot: [plot.zoom(50, plot.curve_area().bottomLeft()) for _ in range(40)],
        lambda plot: plot.resize(0, 0),
    ],
    ids=["no x range", "no y range", "tiny values", "huge values", "far out", "far in", "in at 0", "no size"],
)
def test_it_paints_whatever_it_is_given(app, tof: OwnPlot, spoil):
    tof.set_marker(2)
    tof.set_reference(1.0)
    spoil(tof)
    tof.repaint()  # an error in paintEvent would be raised here by pytest's Qt hook, and is printed otherwise
    app.processEvents()
    (x0, x1), (y0, y1) = tof.view_range()
    assert x0 <= x1 and y0 <= y1
    tof.place_of(1, 1)
    tof.axis_names()


def test_a_curve_needs_as_many_x_as_y_values(plot: OwnPlot):
    with pytest.raises(ValueError, match="as many"):
        plot.set_curves([0, 1, 2], [1, 2])
    with pytest.raises(ValueError, match="as many"):
        plot.set_curves([0, 1], [1, 2], overlay=[[1, 2, 3]])


def test_the_numbers_never_take_more_than_half_of_a_narrow_plot(app, plot: OwnPlot):
    plot.set_curves([0, 1], [1e15, 1e15 + 39])  # numbers of 20 characters
    for width in (254, 150, 60):
        plot.resize(width, 190)
        app.processEvents()
        area = plot.curve_area()
        assert area.left() <= width * 0.45 and area.width() >= width * 0.4
        _rgb(plot)


def test_a_curve_that_goes_away_is_taken_off_the_plot(plot: OwnPlot):
    plot.set_curves([0, 1, 2], [1, 2, 3], overlay=[[3, 2, 1]])
    assert _has(_rgb(plot), DARK.curve).any()
    plot.set_curves((), ())
    assert plot.curve[0].size == 0 and plot.overlay == ()
    area = plot.curve_area().toAlignedRect()
    assert not _has(_rgb(plot)[area.top() : area.bottom() - 1, area.left() + 2 : area.right()], DARK.curve).any()


def test_a_new_floor_holds_at_once(app, plot: OwnPlot):
    plot.zoom_to(up=(-5.0, 5.0))
    app.processEvents()
    watch = _Paints()
    plot.installEventFilter(watch)
    plot.set_floor(0.0)
    assert plot.view_range()[1] == (0.0, 10.0)
    app.processEvents()
    assert watch.count >= 1


def test_the_keys_of_a_plot_that_was_clicked_go_on_to_the_window(app):
    """A plot that was clicked has the focus and keeps no key for itself."""
    holder = QtWidgets.QWidget()
    plot = OwnPlot(parent=holder)
    plot.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
    seen = []
    holder.keyPressEvent = lambda event: seen.append(event.key())  # a stand-in
    holder.show()
    app.processEvents()
    for key in (QtCore.Qt.Key.Key_Right, QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Space):
        QtTest.QTest.keyClick(plot, key)
    assert seen == [QtCore.Qt.Key.Key_Right, QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Space]
    holder.close()


RIGHT = QtCore.Qt.MouseButton.RightButton


def test_a_drag_with_the_right_button_zooms_around_where_it_began(plot: OwnPlot):
    """As pyqtgraph's plots did: to the right and up is closer, 2 % for each pixel."""
    start = plot.curve_area().center().toPoint()
    (x_lo, x_hi), (y_lo, y_hi) = plot.view_range()
    box = plot.curve_area()
    pressed = frame.value_under(
        start.x(), start.y(), (x_lo, x_hi), (y_lo, y_hi), frame.Box(box.x(), box.y(), box.width(), box.height())
    )
    QtTest.QTest.mousePress(plot, RIGHT, pos=start)
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(30, -20))
    (a_lo, a_hi), (b_lo, b_hi) = plot.view_range()
    assert a_hi - a_lo == pytest.approx((x_hi - x_lo) * 1.02**-30) and b_hi - b_lo == pytest.approx(
        (y_hi - y_lo) * 1.02**-20
    )
    after = plot.curve_area()
    still = frame.value_under(
        start.x(), start.y(), (a_lo, a_hi), (b_lo, b_hi), frame.Box(after.x(), after.y(), after.width(), after.height())
    )
    assert still == pytest.approx(pressed, abs=1e-6)  # what was pressed is still under that place
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(-10, 15))  # back past the start: farther than it was
    (c_lo, c_hi), (d_lo, d_hi) = plot.view_range()
    assert c_hi - c_lo == pytest.approx((x_hi - x_lo) * 1.02**10) and d_hi - d_lo == pytest.approx(
        (y_hi - y_lo) * 1.02**15
    )
    QtTest.QTest.mouseRelease(plot, RIGHT, pos=start + QtCore.QPoint(-10, 15))
    assert plot.fits() == (False, False) and plot.fit_button.isVisible()
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(40, 40))  # let go: nothing zooms
    assert plot.view_range() == ((c_lo, c_hi), (d_lo, d_hi))
    plot.fit()
    assert plot.view_range() == ((x_lo, x_hi), (y_lo, y_hi))


def test_a_right_click_that_slips_a_pixel_zooms_nothing(plot: OwnPlot):
    fitted, at = plot.view_range(), plot.curve_area().center().toPoint()
    QtTest.QTest.mousePress(plot, RIGHT, pos=at)
    QtTest.QTest.mouseMove(plot, at + QtCore.QPoint(1, 1))
    QtTest.QTest.mouseRelease(plot, RIGHT, pos=at + QtCore.QPoint(1, 1))
    assert plot.view_range() == fitted and plot.fits() == (True, True)


def test_a_drag_with_the_right_button_leaves_fixed_bins_alone_and_keeps_the_floor(tof: OwnPlot):
    tof.set_floor(0.0)
    start = tof.curve_area().center().toPoint()
    bins, counts = tof.view_range()
    QtTest.QTest.mousePress(tof, RIGHT, pos=start)
    QtTest.QTest.mouseMove(tof, start + QtCore.QPoint(40, 60))  # down: farther
    QtTest.QTest.mouseRelease(tof, RIGHT, pos=start + QtCore.QPoint(40, 60))
    after_bins, after_counts = tof.view_range()
    assert after_bins == bins
    assert (
        after_counts[1] - after_counts[0] == pytest.approx((counts[1] - counts[0]) * 1.02**60)
        and after_counts[0] >= 0.0
    )


def test_a_drag_with_one_button_is_not_taken_over_by_the_other(plot: OwnPlot):
    start = plot.curve_area().center().toPoint()
    QtTest.QTest.mousePress(plot, RIGHT, pos=start)
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(20, 0))
    zoomed = plot.view_range()
    QtTest.QTest.mousePress(plot, LEFT, pos=start + QtCore.QPoint(20, 0))  # the other button, on the way
    QtTest.QTest.mouseRelease(plot, LEFT, pos=start + QtCore.QPoint(20, 0))
    QtTest.QTest.mouseMove(plot, start + QtCore.QPoint(30, 0))
    (lo, hi), up = plot.view_range()
    assert hi - lo == pytest.approx((zoomed[0][1] - zoomed[0][0]) * 1.02**-10) and up == zoomed[1]  # still a zoom
    QtTest.QTest.mouseRelease(plot, RIGHT, pos=start + QtCore.QPoint(30, 0))
