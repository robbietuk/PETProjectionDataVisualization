# SPDX-License-Identifier: Apache-2.0
"""The colour bar that the viewer draws itself (view/colour_bar.py), in real PySide6, offscreen: what it paints,
what it tells the image, and what the mouse does to the levels and to its axis."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from helpers import need
from pet_projection_data_visualization.view.colour_bar import ColourBar
from pet_projection_data_visualization.viewmodel import plot_frame as frame

LEFT, RIGHT = QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.MouseButton.RightButton
NONE, CTRL = QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.KeyboardModifier.ControlModifier
AXIS, RING = "#00ff00", "#ff00ff"  # in no theme and in no colour map of these tests
BLUE_TO_RED = pg.ColorMap([0.0, 1.0], [(0, 0, 255), (255, 0, 0)])
IMAGE = np.array([[0.0, 0.0, 0.0, 0.0], [50.0, 50.0, 100.0, 100.0]])  # half of it 0, a quarter 50, a quarter 100


class Stage:
    """A colour bar beside an image, as in the viewer, and a record of what the bar announced."""

    def __init__(self, bar: type[ColourBar] = ColourBar) -> None:
        self.area = pg.GraphicsLayoutWidget()
        self.area.setBackground("#000000")
        self.image = pg.ImageItem(axisOrder="row-major")
        self.area.addPlot(row=0, col=0).addItem(self.image)
        self.bar = bar()
        self.bar.set_colours(axis=AXIS, ring=RING)
        self.bar.set_colour_map(BLUE_TO_RED)
        self.bar.setImageItem(self.image)
        self.area.addItem(self.bar, row=0, col=1)
        self.moved: list[tuple[float, float]] = []
        self.let_go: list[tuple[float, float]] = []
        self.bar.sigLevelsChanged.connect(lambda bar: self.moved.append(bar.getLevels()))
        self.bar.sigLevelChangeFinished.connect(lambda bar: self.let_go.append(bar.getLevels()))
        self.area.resize(420, 420)
        self.area.show()
        self.image.setImage(IMAGE, autoLevels=False)
        self.bar.setLevels(0.0, 100.0)
        self.moved.clear()
        QtWidgets.QApplication.processEvents()

    def at(self, x: float, y: float) -> QtCore.QPoint:
        """The point ``(x, y)`` of the bar, in the viewport of the area."""
        return self.area.mapFromScene(self.bar.mapToScene(QtCore.QPointF(x, y)))

    def at_level(self, level: float, dx: float = 0.0) -> QtCore.QPoint:
        place = self.bar.place_of(level)
        return self.at(place.x() + dx, place.y())

    def pixels(self) -> np.ndarray:
        """What the bar shows: rows, columns, (red, green, blue)."""
        QtWidgets.QApplication.processEvents()
        corner, size = self.at(0, 0), self.bar.size().toSize()
        shot = self.area.grab(QtCore.QRect(corner, size)).toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
        rows = np.frombuffer(shot.constBits(), dtype=np.uint8).reshape(shot.height(), shot.bytesPerLine())
        return rows[:, : shot.width() * 3].reshape(shot.height(), shot.width(), 3).astype(int)

    def drag(self, start: QtCore.QPoint, stop: QtCore.QPoint, modifiers=NONE, button=LEFT) -> None:
        port = self.area.viewport()
        QtTest.QTest.mouseMove(port, start)
        QtTest.QTest.mousePress(port, button, modifiers, start)
        for step in range(1, 9):
            at = QtCore.QPointF(start) + QtCore.QPointF(stop - start) * step / 8
            move = QtGui.QMouseEvent(
                QtCore.QEvent.Type.MouseMove,
                at,
                port.mapToGlobal(at),
                QtCore.Qt.MouseButton.NoButton,
                button,
                modifiers,
            )
            QtWidgets.QApplication.sendEvent(port, move)
        QtTest.QTest.mouseRelease(port, button, modifiers, stop)
        QtWidgets.QApplication.processEvents()

    def hover(self, at: QtCore.QPoint) -> None:
        port, none = self.area.viewport(), QtCore.Qt.MouseButton.NoButton
        where = QtCore.QPointF(at)
        move = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, where, port.mapToGlobal(where), none, none, NONE)
        QtWidgets.QApplication.sendEvent(port, move)

    def wheel(self, at: QtCore.QPoint, modifiers=CTRL, turn: QtCore.QPoint | None = None) -> None:
        """One notch away from the user, unless ``turn`` says otherwise."""
        turn = QtCore.QPoint(0, 120) if turn is None else turn
        port = self.area.viewport()
        window = self.area.windowHandle()
        QtTest.QTest.wheelEvent(window, QtCore.QPointF(port.mapTo(self.area, at)), turn, stateKey=modifiers)
        QtWidgets.QApplication.processEvents()


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


class CountingBar(ColourBar):
    paints = 0

    def paint(
        self,
        painter: QtGui.QPainter,
        option: QtWidgets.QStyleOptionGraphicsItem,
        widget: QtWidgets.QWidget | None = None,
    ) -> None:
        self.paints += 1
        super().paint(painter, option, widget)


@pytest.fixture(params=[ColourBar])
def stage(app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", -1)  # else pyqtgraph drops moves that come quickly
    made = Stage(request.param)
    yield made
    made.area.close()
    made.area.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _is(pixels: np.ndarray, colour: str, within: int = 60) -> np.ndarray:
    wanted = QtGui.QColor(colour)
    return np.abs(pixels - (wanted.red(), wanted.green(), wanted.blue())).sum(axis=-1) <= within


def _ring(pixels: np.ndarray) -> np.ndarray:
    """Where a line in the colour of the levels is: smoothed at its edges, but far stronger than the fill
    between the levels."""
    return (pixels[..., 0] > 110) & (pixels[..., 1] < 60) & (pixels[..., 2] > 110)


# ---- what it paints -------------------------------------------------------------------------------------
def test_the_strip_has_the_colour_of_the_highest_level_at_the_top(stage: Stage):
    strip, pixels = stage.bar.strip_rect(), stage.pixels()
    column = pixels[:, int(strip.center().x())]
    top, bottom = int(strip.top()) + 2, int(strip.bottom()) - 2
    assert column[top][0] > 240 and column[top][2] < 15  # red
    assert column[bottom][2] > 240 and column[bottom][0] < 15  # blue
    middle = column[(top + bottom) // 2]
    assert abs(middle[0] - middle[2]) < 12 and middle[1] == 0
    assert (np.diff(column[top:bottom, 0]) <= 0).all()  # less red on every row down


def test_the_levels_are_lines_across_the_histogram_at_their_numbers(stage: Stage):
    stage.bar.setLevels(25.0, 75.0)
    box, ring = stage.bar.histogram_box(), _ring(stage.pixels())
    for level in (25.0, 75.0):
        y = round(stage.bar.place_of(level).y())
        assert ring[y - 1 : y + 2, int(box.left) + 3 : int(box.right) - 3].any(axis=0).all()
    rows = np.flatnonzero(ring[:, int(box.left) + 10])
    assert set(rows) <= {*range(round(stage.bar.place_of(75.0).y()) - 2, round(stage.bar.place_of(25.0).y()) + 3)}
    assert not ring[:, : int(box.left) - 1].any()  # nothing of them over the numbers


def test_the_histogram_is_filled_as_far_as_each_level_is_common(stage: Stage):
    box = stage.bar.histogram_box()
    stage.bar.setHistogramRange(0.0, 100.0)
    stage.bar.setLevels(20.0, 30.0)  # the lines and their fill away from the levels that are looked at
    axis = stage.pixels()[..., 1]  # the green of the axis colour

    def reach(level: float) -> int:
        y = round(stage.bar.place_of(level).y())
        rows = axis[y - 2 : y + 3, int(box.left) + 2 : int(box.right) + 1]  # a bin is thinner than a pixel
        return int(np.count_nonzero(rows.max(axis=0) > 40))

    assert reach(0.0) >= box.width - 4  # half of the values: the fullest bin goes all the way
    assert box.width * 0.35 < reach(50.0) < box.width * 0.65 and box.width * 0.35 < reach(100.0) < box.width * 0.65
    assert reach(25.0) <= 2 and reach(75.0) <= 2  # only the edge of the outline


def test_the_numbers_stand_left_of_the_histogram_in_the_colour_of_the_axis(stage: Stage):
    box = stage.bar.histogram_box()
    axis = _is(stage.pixels(), AXIS, within=200)
    numbers = axis[:, : int(box.left) - 8]
    assert numbers.any() and np.count_nonzero(numbers.any(axis=1)) > 20  # several lines of digits
    line = axis[int(box.top) + 5 : int(box.bottom) - 5, int(box.left)]
    assert line.mean() > 0.95  # the line of the axis, but for where the levels cross it


@pytest.mark.parametrize("stage", [CountingBar], indirect=True)
def test_another_image_changes_the_histogram_and_one_step_is_one_paint(stage: Stage, app):
    before, bar = stage.pixels(), stage.bar
    assert isinstance(bar, CountingBar)
    bar.paints = 0
    stage.image.setImage(IMAGE * 3 + 1, autoLevels=False)  # what the pane does for a step
    stage.bar.setLevels(1.0, 301.0)
    stage.bar.autoHistogramRange()
    app.processEvents()
    assert bar.paints == 1
    after = stage.pixels()
    assert stage.bar.getHistogramRange()[1] > 301.0 and not np.array_equal(before, after)


@pytest.mark.parametrize(
    "spoil",
    [
        lambda s: s.bar.setLevels(float("nan"), float("inf")),
        lambda s: s.bar.setHistogramRange(float("-inf"), float("inf")),
        lambda s: s.bar.setHistogramRange(5.0, 5.0, padding=0),
        lambda s: s.image.setImage(np.full((3, 3), np.nan), autoLevels=False),
        lambda s: s.image.setImage(np.full((3, 3), 1e300), autoLevels=False),
        lambda s: s.area.resize(60, 12),
    ],
    ids=["levels", "endless axis", "axis of no length", "no numbers", "huge", "tiny"],
)
def test_it_paints_whatever_it_is_given(stage: Stage, spoil):
    spoil(stage)
    assert stage.pixels().size  # painted without an exception, which Qt would print and pytest would fail on


# ---- what it tells -----------------------------------------------------------------------------------------
def test_the_image_gets_the_levels_and_the_colours_of_the_bar(stage: Stage):
    stage.bar.setLevels(10.0, 60.0)
    assert tuple(need(stage.image.levels)) == (10.0, 60.0)
    table = need(stage.image.lut)
    assert table.shape == (512, 3) and tuple(table[0]) == (0, 0, 255) and tuple(table[-1]) == (255, 0, 0)
    changed = []
    stage.bar.sigLookupTableChanged.connect(changed.append)
    stage.bar.set_colour_map(pg.ColorMap([0.0, 1.0], [(0, 0, 0), (255, 255, 255)]))
    assert changed == [stage.bar] and tuple(need(stage.image.lut)[-1]) == (255, 255, 255)
    np.testing.assert_allclose(stage.bar.getLookupTable(3), [[0, 0, 0], [128, 128, 128], [255, 255, 255]], atol=1)


def test_an_image_that_comes_after_the_colours_gets_them_too(app):
    bar, image = ColourBar(), pg.ImageItem()
    with pytest.raises(ValueError, match="no colour map yet"):
        bar.getLookupTable(4)
    bar.setImageItem(image)  # no colours yet: nothing to give
    assert image.lut is None
    bar.set_colour_map(BLUE_TO_RED)
    assert need(image.lut).shape == (512, 3)
    late = pg.ImageItem()
    bar.setImageItem(late)
    assert need(late.lut).shape == (512, 3)


def test_new_levels_are_announced_once_and_never_as_let_go(stage: Stage):
    stage.bar.setLevels(5.0, 6.0)
    stage.bar.setLevels(5.0, 6.0)
    assert stage.moved == [(5.0, 6.0)] and stage.let_go == []


# ---- the axis -------------------------------------------------------------------------------------------
def test_the_axis_follows_the_image_and_the_levels_until_it_is_pinned(stage: Stage):
    lo, hi = stage.bar.getHistogramRange()
    assert lo < 0.0 and 100.0 < hi < 110.0
    stage.bar.setLevels(0.0, 400.0)
    assert stage.bar.getHistogramRange()[1] > 400.0
    stage.bar.setHistogramRange(0.0, 20.0)
    assert stage.bar.getHistogramRange() == (-2.0, 22.0)
    stage.bar.setHistogramRange(0.0, 20.0, padding=0)
    stage.image.setImage(IMAGE * 9, autoLevels=False)
    stage.bar.setLevels(0.0, 900.0)
    assert stage.bar.getHistogramRange() == (0.0, 20.0)
    stage.bar.autoHistogramRange()
    assert stage.bar.getHistogramRange()[1] > 900.0


def test_the_bar_gets_wider_for_long_numbers_at_once_and_narrower_only_with_room_to_spare(stage: Stage):
    narrow = stage.bar.size().width()
    stage.bar.setHistogramRange(0.0, 123456789.0)
    QtWidgets.QApplication.processEvents()
    wide = stage.bar.size().width()
    assert wide > narrow + 15
    metrics = QtGui.QFontMetricsF(stage.bar.font())
    assert stage.bar.histogram_box().left >= metrics.horizontalAdvance("1.2e+08")

    def longest(texts: tuple[str, ...]) -> float:
        return max(metrics.horizontalAdvance(text) for text in texts)

    # numbers that are a little shorter, by less than the bar gives back; which they are depends on the font
    for top in (2e8, 1e8, 9e7, 5e7, 2e7):
        shorter = frame.numbers((0.0, top), stage.bar.histogram_box().height, 40, plain=True)
        if (
            0
            < longest(frame.numbers(stage.bar.getHistogramRange(), stage.bar.histogram_box().height, 40, plain=True))
            - longest(shorter)
            <= 9
        ):
            stage.bar.setHistogramRange(0.0, top, padding=0)
            QtWidgets.QApplication.processEvents()
            assert stage.bar.size().width() == wide
            break
    stage.bar.setHistogramRange(0.0, 9.0)
    QtWidgets.QApplication.processEvents()
    assert stage.bar.size().width() == narrow


def test_only_the_histogram_and_its_numbers_count_as_the_axis(stage: Stage):
    box, strip = stage.bar.histogram_box(), stage.bar.strip_rect()

    def scene(x: float, y: float) -> QtCore.QPointF:
        return stage.bar.mapToScene(QtCore.QPointF(x, y))

    assert stage.bar.axis_contains(scene(3, 100)) and stage.bar.axis_contains(scene(box.right - 2, 100))
    assert not stage.bar.axis_contains(scene(strip.center().x(), 100))
    assert not stage.bar.axis_contains(scene(-5, 100)) and not stage.bar.axis_contains(scene(3, -5))


# ---- the mouse ------------------------------------------------------------------------------------------
def test_a_drag_of_a_level_line_moves_that_level_and_says_so_all_the_way(stage: Stage):
    stage.drag(stage.at_level(100.0), stage.at_level(60.0))
    low, high = stage.bar.getLevels()
    assert low == 0.0 and high == pytest.approx(60.0, abs=1.0)
    assert len(stage.moved) >= 5 and stage.moved[-1] == (low, high) and stage.let_go == [(low, high)]
    assert [h for _, h in stage.moved] == sorted((h for _, h in stage.moved), reverse=True)
    assert tuple(need(stage.image.levels)) == (low, high)


def test_a_drag_between_the_levels_moves_both(stage: Stage):
    stage.bar.setHistogramRange(0.0, 100.0)
    stage.bar.setLevels(20.0, 60.0)
    stage.moved.clear()
    stage.drag(stage.at_level(40.0), stage.at_level(70.0))
    low, high = stage.bar.getLevels()
    assert low == pytest.approx(50.0, abs=1.0) and high - low == pytest.approx(40.0)
    assert stage.let_go == [(low, high)]


def test_a_level_does_not_pass_the_other_one(stage: Stage):
    stage.bar.setLevels(20.0, 60.0)
    stage.drag(stage.at_level(20.0), stage.at_level(95.0))
    assert stage.bar.getLevels() == (60.0, 60.0)


@pytest.mark.parametrize("where", ["beside the levels", "the strip", "the numbers", "right button"])
def test_a_drag_anywhere_else_changes_nothing(stage: Stage, where):
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    stage.bar.setLevels(20.0, 60.0)
    stage.moved.clear()
    strip = stage.bar.strip_rect()
    start, button = {
        "beside the levels": (stage.at_level(80.0), LEFT),
        "the strip": (stage.at(strip.center().x(), stage.bar.place_of(60.0).y()), LEFT),
        "the numbers": (stage.at(4, stage.bar.place_of(60.0).y()), LEFT),
        "right button": (stage.at_level(60.0), RIGHT),
    }[where]
    stage.drag(start, start + QtCore.QPoint(0, 50), button=button)
    assert stage.bar.getLevels() == (20.0, 60.0) and stage.bar.getHistogramRange() == (0.0, 100.0)
    assert stage.moved == [] and stage.let_go == []
    assert QtWidgets.QApplication.activePopupWidget() is None


@pytest.mark.parametrize("on_the_numbers", [False, True])
def test_a_drag_with_ctrl_slides_the_axis_with_the_mouse_and_leaves_the_levels(stage: Stage, on_the_numbers):
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    stage.bar.setLevels(20.0, 60.0)
    stage.moved.clear()
    start = stage.at(4, stage.bar.place_of(40.0).y()) if on_the_numbers else stage.at_level(80.0)
    stage.drag(start, start + QtCore.QPoint(0, 40), CTRL)
    lo, hi = stage.bar.getHistogramRange()
    per_pixel = 100.0 / stage.bar.histogram_box().height
    assert lo == pytest.approx(40 * per_pixel, rel=0.05) and hi - lo == pytest.approx(100.0)
    assert stage.bar.getLevels() == (20.0, 60.0) and stage.moved == [] and stage.let_go == []
    stage.image.setImage(IMAGE * 2, autoLevels=False)
    assert stage.bar.getHistogramRange() == (lo, hi)  # it stays where the user put it


def test_ctrl_and_the_wheel_zoom_the_axis_around_the_mouse_and_the_wheel_alone_does_nothing(stage: Stage):
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    stage.wheel(stage.at_level(75.0), NONE)
    stage.wheel(stage.at_level(75.0), CTRL, QtCore.QPoint(120, 0))  # sideways
    assert stage.bar.getHistogramRange() == (0.0, 100.0)
    stage.wheel(stage.at_level(75.0))
    lo, hi = stage.bar.getHistogramRange()
    assert 0.0 < lo < 75.0 < hi < 100.0 and (75.0 - lo) / (hi - lo) == pytest.approx(0.75, abs=0.01)
    stage.wheel(stage.at_level(75.0), turn=QtCore.QPoint(0, -240))
    assert stage.bar.getHistogramRange()[0] < 0.0
    assert stage.bar.getLevels() == (0.0, 100.0) and stage.moved == []


def test_the_level_under_the_mouse_is_drawn_wider(stage: Stage):
    stage.bar.setLevels(20.0, 60.0)
    counts = []
    for at in (stage.at_level(90.0), stage.at_level(60.0), stage.at_level(40.0), QtCore.QPoint(5, 5)):
        stage.hover(at)
        counts.append(int(stage.pixels()[..., 0].sum()))  # the red of the levels' colour, however it is smoothed
    thin, one, both, left = counts
    assert thin < one < both and left == thin


def test_ctrl_does_not_keep_a_drag_from_a_level(stage: Stage):
    """As in pyqtgraph: on a level line, or between the two, a drag moves levels with or without Ctrl."""
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    stage.bar.setLevels(20.0, 60.0)
    stage.drag(stage.at_level(60.0), stage.at_level(80.0), CTRL)
    assert stage.bar.getLevels() == (20.0, pytest.approx(80.0, abs=1.0))
    assert stage.bar.getHistogramRange() == (0.0, 100.0)


@pytest.mark.parametrize("moves", [8, 200])
def test_a_level_dragged_past_the_end_of_a_following_axis_stays_under_the_mouse(stage: Stage, moves):
    """The axis follows the levels, but not while the mouse holds one: every move would stretch the axis, and the
    next move would then be worth more, without end."""
    before = stage.bar.getHistogramRange()
    per_pixel = (before[1] - before[0]) / stage.bar.histogram_box().height
    start, port = stage.at_level(100.0), stage.area.viewport()
    QtTest.QTest.mousePress(port, LEFT, NONE, start)
    for step in range(1, moves + 1):
        at = QtCore.QPointF(start) - QtCore.QPointF(0, 30 * step / moves)
        none = QtCore.Qt.MouseButton.NoButton
        move = QtGui.QMouseEvent(QtCore.QEvent.Type.MouseMove, at, port.mapToGlobal(at), none, LEFT, NONE)
        QtWidgets.QApplication.sendEvent(port, move)
    assert stage.bar.getHistogramRange() == before  # still, under the mouse
    assert stage.bar.getLevels()[1] == pytest.approx(100.0 + 30 * per_pixel, rel=0.05)
    QtTest.QTest.mouseRelease(port, LEFT, NONE, start - QtCore.QPoint(0, 30))
    high = stage.bar.getLevels()[1]
    assert high == pytest.approx(100.0 + 30 * per_pixel, rel=0.05) and stage.let_go == [(0.0, high)]
    assert stage.bar.getHistogramRange()[1] > high  # let go, and nobody pinned the axis: it shows the level again


def test_a_listener_that_pins_the_axis_when_a_level_is_let_go_keeps_it(stage: Stage):
    """What the pane does: a lock made by a drag keeps the axis where the user sees it."""
    before = stage.bar.getHistogramRange()
    stage.bar.sigLevelChangeFinished.connect(lambda bar: bar.setHistogramRange(*before, padding=0))
    stage.drag(stage.at_level(100.0), stage.at_level(100.0) - QtCore.QPoint(0, 30))
    assert stage.bar.getLevels()[1] > before[1] and stage.bar.getHistogramRange() == before


@pytest.mark.parametrize("levels", [(0.0, 1.0), (3.0, 4.0)])
def test_an_image_has_levels_before_the_first_are_set_and_also_when_they_are_the_bars_first(app, levels):
    """An image without levels cannot be painted: Qt ended the program for a first slice of 0 to 1."""
    bar, image = ColourBar(), pg.ImageItem()
    bar.setImageItem(image)
    assert tuple(need(image.levels)) == (0.0, 1.0)
    bar.setLevels(*levels)
    assert tuple(need(image.levels)) == levels


def test_the_numbers_are_measured_in_the_font_that_paints_them(stage: Stage):
    stage.bar.setHistogramRange(0.0, 9.0)
    QtWidgets.QApplication.processEvents()
    small = stage.bar.size().width()
    stage.area.setStyleSheet("font-size: 30px")  # as a theme's style sheet sets the font of the image area
    stage.bar.set_colours(axis=AXIS, ring=RING)  # what the pane does with a new theme
    stage.bar.setHistogramRange(0.0, 123456789.0)
    QtWidgets.QApplication.processEvents()
    metrics = QtGui.QFontMetricsF(stage.area.viewport().font())
    assert metrics.height() > 30 and stage.bar.histogram_box().left >= metrics.horizontalAdvance("1.2e+08")
    assert stage.bar.size().width() > small + 60
    green = _is(stage.pixels(), AXIS, within=200)
    assert not green[:, 0].any()  # no number is cut off at the left edge


def test_a_bar_of_another_height_fits_its_axis_again(stage: Stage):
    tall = stage.bar.getHistogramRange()
    stage.area.resize(420, 90)
    QtWidgets.QApplication.processEvents()
    low = stage.bar.getHistogramRange()
    assert low[0] < tall[0] and low[1] > tall[1]  # the same room in pixels is more of a short axis


def test_ctrl_and_a_drag_with_the_right_button_zoom_the_axis_around_where_it_began(stage: Stage):
    """As in pyqtgraph: up is closer, 2 % for each pixel, and the level that was pressed stays where it is."""
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    stage.bar.setLevels(20.0, 60.0)
    stage.moved.clear()
    start = stage.at_level(80.0)
    stage.drag(start, start - QtCore.QPoint(0, 40), CTRL, button=RIGHT)
    lo, hi = stage.bar.getHistogramRange()
    assert hi - lo == pytest.approx(100.0 * 1.02**-40, rel=0.03)
    assert (80.0 - lo) / (hi - lo) == pytest.approx(0.8, abs=0.01)
    stage.drag(start, start + QtCore.QPoint(0, 40), CTRL, button=RIGHT)  # down: farther, back to where it was
    assert stage.bar.getHistogramRange() == pytest.approx((0.0, 100.0), abs=3.0)
    assert stage.bar.getLevels() == (20.0, 60.0) and stage.moved == [] and stage.let_go == []
    stage.image.setImage(IMAGE * 5, autoLevels=False)
    assert stage.bar.getHistogramRange() == pytest.approx((0.0, 100.0), abs=3.0)  # it stays where the user put it


@pytest.mark.parametrize("where", ["no ctrl", "the strip"])
def test_a_drag_with_the_right_button_zooms_nothing_without_ctrl_or_on_the_strip(stage: Stage, where):
    stage.bar.setHistogramRange(0.0, 100.0, padding=0)
    strip = stage.bar.strip_rect()
    start = stage.at_level(80.0) if where == "no ctrl" else stage.at(strip.center().x(), stage.bar.place_of(80.0).y())
    stage.drag(start, start - QtCore.QPoint(0, 40), NONE if where == "no ctrl" else CTRL, button=RIGHT)
    assert stage.bar.getHistogramRange() == (0.0, 100.0)
    assert QtWidgets.QApplication.activePopupWidget() is None
