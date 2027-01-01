# SPDX-License-Identifier: Apache-2.0
"""The numbers of a plot that the view draws itself (viewmodel/plot_frame.py): ranges, ticks and pixels."""

import math

import numpy as np
import pytest

from pet_projection_data_visualization.viewmodel import plot_frame as frame

BOX = frame.Box(left=50, top=10, width=200, height=100)


# ---- ranges ---------------------------------------------------------------------------------------------
def test_a_fitted_range_leaves_room_at_both_ends_and_more_in_a_small_plot():
    lo, hi = frame.fitted(0.0, 10.0, 400)
    assert lo < 0.0 and hi > 10.0 and -lo == pytest.approx(hi - 10.0)
    small = frame.fitted(0.0, 10.0, 100)
    assert small[1] - small[0] > hi - lo
    assert frame.padding_for(1e9) == 0.02 and frame.padding_for(4) == 0.1 and frame.padding_for(0) == 0.1


@pytest.mark.parametrize("value", [0.0, 3.0, -2.5])
def test_one_value_gets_a_range_around_it(value):
    lo, hi = frame.fitted(value, value, 100)
    assert lo < value < hi


def test_a_range_of_values_that_are_no_numbers_is_the_default_one():
    assert frame.fitted(math.nan, 1.0, 100) == (0.0, 1.0)
    assert frame.fitted(0.0, math.inf, 100) == (0.0, 1.0)


def test_bounds_skip_what_is_not_a_number_and_empty_curves():
    values = [np.array([1.0, math.nan, 5.0]), np.array([]), np.array([math.inf, -2.0]), np.array([math.nan])]
    assert frame.bounds(values) == (-2.0, 5.0)
    assert frame.bounds([np.array([math.nan, math.inf])]) is None
    assert frame.bounds([]) is None


def test_following_fits_all_curves_and_a_value_that_must_be_seen_too():
    curves = [np.array([1.0, 2.0]), np.array([0.5, 3.0])]
    lo, hi = frame.following(curves, 100) or (math.nan, math.nan)
    assert lo < 0.5 and hi > 3.0
    with_reference = frame.following(curves, 100, also=10.0)
    assert with_reference is not None and with_reference[1] > 10.0
    assert frame.following([np.array([])], 100) is None
    assert frame.following([np.array([])], 100, also=4.0) is not None  # the value alone


def test_a_floor_moves_the_range_up_and_keeps_its_length():
    assert frame.held((-2.0, 8.0), 0.0) == (0.0, 10.0)
    assert frame.held((1.0, 8.0), 0.0) == (1.0, 8.0)
    assert frame.held((-2.0, 8.0), None) == (-2.0, 8.0)


def test_zooming_keeps_the_value_under_the_cursor_where_it_is():
    view = (0.0, 10.0)
    closer = frame.zoomed(view, 2.5, 1)
    assert closer[1] - closer[0] == pytest.approx(10.0 * frame.ZOOM_PER_NOTCH)
    assert (2.5 - closer[0]) / (closer[1] - closer[0]) == pytest.approx(0.25)
    back = frame.zoomed(closer, 2.5, -1)
    assert back == pytest.approx(view)
    assert frame.zoomed(view, 2.5, -30, floor=0.0)[0] == 0.0  # far out: not below the floor


def test_panning_and_dragging_move_the_range():
    assert frame.panned((0.0, 10.0), 2.0) == (2.0, 12.0)
    assert frame.panned((0.0, 10.0), -2.0, floor=0.0) == (0.0, 10.0)
    assert frame.dragged((0.0, 10.0), 20, 200) == pytest.approx((-1.0, 9.0))  # what is shown moves up the axis
    assert frame.dragged((0.0, 10.0), -20, 200) == pytest.approx((1.0, 11.0))
    assert frame.dragged((0.0, 10.0), 20, 0) == (0.0, 10.0)  # a plot without size


# ---- ticks ----------------------------------------------------------------------------------------------
def _numbers(axis: frame.Axis) -> list[str]:
    return [tick.text for tick in axis.ticks if tick.text]


def test_ticks_are_round_numbers_with_four_small_ones_between():
    axis = frame.axis((0.0, 1.0), 200, 34)
    assert _numbers(axis) == ["0", "0.2", "0.4", "0.6", "0.8", "1.0"] and axis.scale == ""
    values = [tick.value for tick in axis.ticks]
    assert values == pytest.approx([n * 0.04 for n in range(26)])
    assert all(0.0 <= value <= 1.0 + 1e-9 for value in values)


def test_fewer_pixels_give_fewer_numbers():
    assert len(_numbers(frame.axis((0.0, 1.0), 60, 34))) < len(_numbers(frame.axis((0.0, 1.0), 400, 34)))
    assert len(_numbers(frame.axis((0.0, 1.0), 5, 34))) >= 1


@pytest.mark.parametrize(
    ("view", "numbers", "scale"),
    [
        ((0.0, 62000.0), ["0", "20", "40", "60"], "x1e+03"),
        ((0.001, 0.004), ["1", "2", "3", "4"], "x1e-03"),
        ((-50.0, 50.0), ["-50", "0", "50"], ""),
        ((0.0, 2.5e7), ["0", "10", "20"], "x1e+06"),
    ],
)
def test_large_and_small_numbers_share_their_power_of_ten(view, numbers, scale):
    axis = frame.axis(view, 150, 34)
    assert _numbers(axis) == numbers and axis.scale == scale


def test_zero_is_written_without_a_sign_or_decimals():
    assert "0" in _numbers(frame.axis((-0.3, 0.3), 200, 34))
    assert "-0.0" not in _numbers(frame.axis((-0.3, 0.3), 200, 34))


@pytest.mark.parametrize("view", [(1.0, 1.0), (2.0, 1.0), (0.0, math.inf), (math.nan, 1.0)])
def test_a_range_that_cannot_be_shown_has_no_ticks(view):
    assert frame.axis(view, 200, 34) == frame.Axis((), "")
    assert frame.axis((0.0, 1.0), 0, 34) == frame.Axis((), "")


def test_an_axis_that_counts_has_ticks_at_whole_numbers_only():
    every = frame.axis((-0.5, 8.5), 400, 24, whole=True)
    assert _numbers(every) == [str(n) for n in range(9)] and len(every.ticks) == 9
    some = frame.axis((-0.5, 8.5), 200, 24, whole=True)
    assert _numbers(some) == ["0", "2", "4", "6", "8"]
    assert [tick.value for tick in some.ticks] == [float(n) for n in range(9)]
    negative = frame.axis((-16.5, 16.5), 200, 24, whole=True)
    assert all(tick.value == int(tick.value) for tick in negative.ticks) and "-15" in _numbers(negative)
    many = frame.axis((0.0, 300.0), 200, 24, whole=True)
    assert all(tick.value == int(tick.value) for tick in many.ticks)


def test_a_huge_range_does_not_make_ticks_without_end():
    assert len(frame.axis((0.0, 1e9), 1e7, 1).ticks) <= 400
    assert len(frame.axis((0.0, 1e6), 1e7, 1, whole=True).ticks) <= 401


# ---- pixels ---------------------------------------------------------------------------------------------
def test_values_grow_to_the_right_and_upwards():
    assert frame.place(0.0, 0.0, (0.0, 10.0), (0.0, 4.0), BOX) == (50.0, 110.0)  # bottom left
    assert frame.place(10.0, 4.0, (0.0, 10.0), (0.0, 4.0), BOX) == (250.0, 10.0)  # top right
    assert frame.value_under(150.0, 60.0, (0.0, 10.0), (0.0, 4.0), BOX) == pytest.approx((5.0, 2.0))
    assert BOX.right == 250 and BOX.bottom == 110


def test_the_lines_of_a_curve_join_its_points_and_leave_a_gap_at_what_is_no_number():
    x = np.array([0.0, 5.0, 10.0])
    lines = frame.segments(x, np.array([0.0, 4.0, 0.0]), (0.0, 10.0), (0.0, 4.0), BOX)
    np.testing.assert_allclose(lines, [[50, 110, 150, 10], [150, 10, 250, 110]])
    gap = frame.segments(np.arange(5.0), np.array([0.0, 1.0, math.nan, 1.0, 2.0]), (0.0, 4.0), (0.0, 2.0), BOX)
    assert len(gap) == 2 and np.isfinite(gap).all()
    assert len(frame.segments(np.array([1.0]), np.array([1.0]), (0.0, 4.0), (0.0, 2.0), BOX)) == 0
    assert len(frame.segments(*frame.NO_CURVE, (0.0, 4.0), (0.0, 2.0), BOX)) == 0


def test_a_curve_is_kept_as_numbers_that_can_be_computed_with():
    x, y = frame.curve([0, 1, 2], (3, 4, 5))
    assert x.dtype == np.float64 and y.tolist() == [3.0, 4.0, 5.0]


def test_the_axes_and_the_guide_lines_lie_on_the_edges_of_the_box():
    left, bottom = frame.frame_lines(BOX)
    assert left == (50, 10, 50, 110) and bottom == (50, 110, 250, 110)
    assert frame.upright(5.0, (0.0, 10.0), BOX) == (150.0, 10, 150.0, 110)
    assert frame.level(1.0, (0.0, 4.0), BOX) == (50, 85.0, 250, 85.0)


def test_the_marks_under_and_beside_the_box_point_away_from_it():
    below = frame.bottom_marks((0.0, 10.0), BOX, 56, long=6, short=3, gap=4)
    assert below.lines[0] == (50, 110, 50, 116)  # at 0, a numbered tick
    assert below.labels[0] == frame.Label("0", 50, 120)
    assert {line[3] - line[1] for line in below.lines} == {3, 6}
    assert all(50 <= line[0] <= 250 and line[0] == line[2] == round(line[0]) for line in below.lines)
    beside = frame.left_marks((0.0, 4.0), BOX, 34, long=6, short=3, gap=4)
    assert beside.lines[0] == (44, 110, 50, 110) and beside.labels[0] == frame.Label("0", 40, 110)
    assert all(10 <= line[1] <= 110 and line[1] == line[3] for line in beside.lines)
    assert [label.y for label in beside.labels] == sorted((label.y for label in beside.labels), reverse=True)
    counted = frame.bottom_marks((-0.5, 8.5), BOX, 24, 6, 3, 4, whole=True)
    assert len(counted.lines) == 9
    assert frame.left_marks((0.0, 62000.0), BOX, 34, 6, 3, 4).scale == "x1e+03"


def test_a_low_plot_has_two_numbers_beside_it_when_they_do_not_touch():
    """One number gives no scale: the profiles in the first window size showed only 0."""
    view = (-9.0, 192.0)
    assert _numbers(frame.axis(view, 24, 22)) == ["0"]
    assert _numbers(frame.upright_axis(view, 24, 22)) == ["0", "100"] == list(frame.numbers(view, 24, 22))
    marks = frame.left_marks(view, frame.Box(50, 10, 200, 24), 22, 6, 3, 4)
    assert [label.text for label in marks.labels] == ["0", "100"]
    assert marks.labels[0].y - marks.labels[1].y >= 11
    assert frame.upright_axis(view, 12, 22) == frame.axis(view, 12, 22)  # they would touch
    assert frame.upright_axis(view, 100, 22) == frame.axis(view, 100, 22)  # enough of them already


# ---- what must not raise --------------------------------------------------------------------------------
def test_a_range_without_length_puts_everything_in_the_middle():
    assert frame.pixel_of(3.0, (3.0, 3.0), 50, 200) == 150
    assert frame.upright(3.0, (3.0, 3.0), BOX) == (150.0, 10, 150.0, 110)
    assert frame.level(1.0, (1.0, 1.0), BOX) == (50, 60.0, 250, 60.0)
    px, py = frame.pixels_of(np.array([1.0]), np.array([1.0]), (1.0, 1.0), (1.0, 1.0), BOX)
    assert np.isfinite(px).all() and np.isfinite(py).all()


def test_values_too_small_or_too_far_apart_for_a_float_give_a_range_and_no_error():
    tiny = frame.following([np.array([0.0, 5e-324, 1e-323])], 100)
    assert tiny is not None and frame.axis(tiny, 100, 34) == frame.Axis((), "")
    huge = frame.following([np.array([1.7e308, -1.7e308, 0.0])], 100)
    assert huge == (-1.7e308, 1.7e308)
    assert frame.axis((-1.7e308, 1.7e308), 100, 34) == frame.Axis((), "")  # its length is no number


def test_the_wheel_cannot_zoom_past_what_a_float_holds():
    assert math.isfinite(frame.zoomed((0.0, 1.0), 0.5, -1e6)[1])
    assert frame.zoomed((0.0, 1.0), 0.5, -1e6) == frame.zoomed((0.0, 1.0), 0.5, -200)
    view = (0.0, 1.0)
    for _ in range(100):
        view = frame.zoomed(view, 0.0, 200)  # at 0, where no digits run out
    assert view[1] > 1e-300


def test_the_wheel_beside_an_axis_zooms_that_axis_only():
    across, up = (0.0, 10.0), (0.0, 4.0)
    both = frame.zoomed_at(across, up, 150, 60, 1, BOX)
    assert both[0] not in (None, across) and both[1] not in (None, up)
    assert frame.zoomed_at(across, up, 20, 60, 1, BOX) == (None, both[1])  # left of the box
    assert frame.zoomed_at(across, up, 150, 120, 1, BOX) == (both[0], None)  # under it
    assert frame.zoomed_at(across, up, 150, 60, -30, BOX, floor=0.0)[1] == (
        0.0,
        pytest.approx(4.0 / frame.ZOOM_PER_NOTCH**30),
    )


def test_the_numbers_of_an_axis_are_known_before_it_is_drawn():
    view = (1000001.0, 1000014.0)
    assert frame.numbers(view, 100, 22) == tuple(tick.text for tick in frame.axis(view, 100, 22).ticks if tick.text)
    assert all(len(text) >= 8 for text in frame.numbers(view, 100, 22))
    assert frame.numbers((0.0, 1.0), 100, 22) == ("0", "0.5", "1.0")
    assert frame.numbers((1.0, 1.0), 100, 22) == ()


def test_a_curve_with_unequal_rows_is_refused():
    with pytest.raises(ValueError, match="as many"):
        frame.curve([0, 1, 2], [1, 2])


# ---- zoom by a drag with the right button ------------------------------------------------------------------
def test_a_drag_with_the_right_button_zooms_two_percent_for_each_pixel_around_a_value():
    lo, hi = frame.drag_zoomed((0.0, 100.0), 25.0, 10)
    assert hi - lo == pytest.approx(100.0 * 1.02**-10) and (25.0 - lo) / (hi - lo) == pytest.approx(0.25)
    assert frame.drag_zoomed((0.0, 100.0), 25.0, 15) == pytest.approx(frame.zoomed((0.0, 100.0), 25.0, 1))
    out = frame.drag_zoomed((0.0, 100.0), 25.0, -10)
    assert out[1] - out[0] == pytest.approx(100.0 * 1.02**10)
    assert frame.drag_zoomed((0.0, 100.0), 25.0, 0) == (0.0, 100.0)
    assert frame.drag_zoomed((0.0, 100.0), 25.0, -10, floor=0.0)[0] == 0.0


def test_a_drag_with_the_right_button_beside_an_axis_zooms_that_axis_only():
    across, up = (0.0, 10.0), (0.0, 100.0)
    inside = frame.drag_zoomed_at(across, up, 150, 60, 10, 20, BOX)
    assert inside[0] == pytest.approx(frame.drag_zoomed(across, 5.0, 10))
    assert inside[1] == pytest.approx(frame.drag_zoomed(up, 50.0, 20))
    beside = frame.drag_zoomed_at(across, up, 20, 60, 10, 20, BOX)
    assert beside[0] is None and beside[1] == pytest.approx(frame.drag_zoomed(up, 50.0, 20))
    below = frame.drag_zoomed_at(across, up, 150, 130, 10, 20, BOX)
    assert below[1] is None and below[0] == pytest.approx(frame.drag_zoomed(across, 5.0, 10))
    held = frame.drag_zoomed_at(across, up, 150, 60, 0, -50, BOX, floor=0.0)[1]
    assert held is not None and held[0] == 0.0


def test_the_name_of_the_left_axis_is_centred_on_it_and_whole_in_a_low_plot():
    assert frame.name_place(BOX, 40.0, 150.0) == (BOX.bottom, BOX.height)  # it fits: along the axis
    low = frame.Box(left=50, top=6, width=200, height=30)
    start, room = frame.name_place(low, 44.0, 76.0)
    assert (start, room) == (46.0, 46.0)  # centred it would begin 2 pixels above the widget: it begins at its top
    tall = frame.Box(left=50, top=20, width=200, height=30)
    assert frame.name_place(tall, 44.0, 76.0) == (tall.bottom + 8.0, 46.0)  # as far past one end as the other
    assert frame.name_place(low, 200.0, 76.0) == (76.0, 76.0)  # never more than the widget
    for width in (40.0, 50.0, 60.0, 70.0):  # such as "counts (x1e+03)": past the top of the widget at no width
        start, room = frame.name_place(low, width, 76.0)
        assert start - room >= 0.0 and start <= 76.0
    assert frame.name_place(frame.Box(left=50, top=40, width=200, height=30), 44.0, 76.0)[0] == 76.0  # nor below it
