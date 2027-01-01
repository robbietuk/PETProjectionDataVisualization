# SPDX-License-Identifier: Apache-2.0
"""The numbers of the colour bar that the view draws itself (viewmodel/level_bar.py): the histogram of a slice,
where it and the levels lie, and what the mouse takes hold of."""

import warnings

import numpy as np
import pytest

from helpers import need
from pet_projection_data_visualization.viewmodel import level_bar as bar
from pet_projection_data_visualization.viewmodel import plot_frame as frame

BOX = frame.Box(left=40, top=10, width=50, height=200)
VIEW = (0.0, 100.0)  # so one pixel of BOX is half a level


# ---- the histogram --------------------------------------------------------------------------------------
def test_the_histogram_reaches_from_the_smallest_to_the_largest_value():
    image = np.array([[2.0, 2.0, 2.0], [6.0, 6.0, 10.0]])
    levels, shares = need(bar.level_histogram(image))
    assert levels.shape == shares.shape == (bar.BINS,)
    assert (levels[0], levels[-1]) == (2.0, 10.0) and (np.diff(levels) > 0).all()
    assert shares[0] == 1.0 and shares[-1] == pytest.approx(1 / 3)  # shares of the fullest bin
    assert shares[bar.BINS // 2] == pytest.approx(2 / 3) and np.count_nonzero(shares) == 3


def test_values_that_are_no_numbers_are_left_out_of_the_histogram():
    image = np.array([[np.nan, 1.0], [np.inf, 3.0]])
    levels, shares = need(bar.level_histogram(image))
    assert (levels[0], levels[-1]) == (1.0, 3.0) and shares.sum() == 2.0


@pytest.mark.parametrize(
    "image", [np.empty((0, 4)), np.full((3, 3), np.nan), np.zeros(5), np.zeros((2, 2, 2))], ids=str
)
def test_there_is_no_histogram_of_nothing(image):
    assert bar.level_histogram(image) is None


def test_one_value_gets_a_histogram_of_its_own():
    levels, shares = need(bar.level_histogram(np.full((4, 4), 7.0)))
    assert (levels[0], levels[-1]) == (7.0, 8.0) and shares[0] == 1.0 and shares[1:].sum() == 0.0


def test_a_large_slice_is_read_in_steps_and_whole_numbers_are_counted_too():
    image = np.zeros((1000, 3000), dtype=np.int32)
    image[::5, ::15] = 9  # every value that the steps of 5 and 15 look at
    levels, shares = need(bar.level_histogram(image))
    assert (levels[0], levels[-1]) == (9.0, 10.0) and shares[0] == 1.0
    assert need(bar.level_histogram(image[:150, :150]))[1][0] == 1.0  # small: every value, most of them 0


def test_numbers_at_the_ends_of_their_type_raise_no_warning():
    huge = np.finfo(np.float32).max
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        levels, shares = need(bar.level_histogram(np.array([[-huge, huge]], dtype=np.float32)))
        assert (levels[0], levels[-1]) == (-huge, huge) and shares[0] == shares[-1] == 1.0
        widest = np.finfo(np.float64).max
        assert bar.level_histogram(np.array([[-widest, widest]])) is None  # nothing can count between these


# ---- where things are drawn -----------------------------------------------------------------------------
def test_the_axis_shows_all_of_the_histogram_and_both_levels():
    histogram = (np.linspace(10.0, 20.0, 5), np.ones(5))
    for levels, (lowest, highest) in (((12.0, 18.0), (10.0, 20.0)), ((-5.0, 30.0), (-5.0, 30.0))):
        lo, hi = bar.shown_range(histogram, levels, 200)
        assert lo < lowest and hi > highest and hi - lo < 1.3 * (highest - lowest)
    lo, hi = bar.shown_range(None, (1.0, 2.0), 200)
    assert lo < 1.0 and 2.0 < hi < 2.2


def test_the_outline_starts_and_ends_at_the_left_edge_and_the_fullest_bin_reaches_the_right_one():
    histogram = (np.array([0.0, 50.0, 100.0]), np.array([0.5, 1.0, 0.0]))
    px, py = bar.outline(histogram, VIEW, BOX)
    np.testing.assert_allclose(px, [40, 65, 90, 40, 40])
    np.testing.assert_allclose(py, [210, 210, 110, 10, 10])  # the largest level is at the top


def test_an_outline_that_cannot_be_placed_is_empty():
    histogram = (np.array([0.0, 1.0]), np.array([1.0, 1.0]))
    for view in ((0.0, np.inf), (np.nan, 1.0)):
        assert bar.outline(histogram, view, BOX)[0].size == 0
    assert bar.outline((np.empty(0), np.empty(0)), VIEW, BOX)[0].size == 0


def test_the_levels_lie_where_the_axis_has_their_numbers():
    assert bar.level_places((25.0, 100.0), VIEW, BOX) == (160.0, 10.0)


def test_the_parts_of_the_bar_lie_beside_each_other():
    box = bar.histogram_box(numbers=30.0, tick=10.0, top=9.0, width=45.0, height=200.0)
    assert box == frame.Box(40.0, 9.0, 45.0, 182.0)
    assert bar.histogram_box(30.0, 10.0, 9.0, 45.0, 5.0).height == 1.0  # never nothing, never less
    assert bar.strip_left(box, 10.0) == 95.0
    assert bar.level_place(75.0, VIEW, BOX) == (65.0, 60.0)


# ---- the mouse ------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("py", "held"),
    [(160, "low"), (164, "low"), (156, "low"), (60, "high"), (56, "high"), (110, "both"), (166, None), (54, None)],
)
def test_a_press_takes_hold_of_a_level_near_it_or_of_both_between_them(py, held):
    assert bar.grip(py, (25.0, 75.0), VIEW, BOX, reach=5) == held


def test_of_two_levels_within_reach_the_nearer_one_is_held_and_the_high_one_when_they_are_the_same():
    assert bar.grip(121, (40.0, 44.0), VIEW, BOX, reach=5) == "high"  # the levels are at 130 and 122
    assert bar.grip(129, (40.0, 44.0), VIEW, BOX, reach=5) == "low"
    assert bar.grip(130, (40.0, 40.0), VIEW, BOX, reach=5) == "high"  # which can then be pulled up and away


def test_a_level_stops_at_the_other_one_and_both_move_together():
    assert bar.moved_levels("both", (2.0, 5.0), -3.0) == (-1.0, 2.0)
    assert bar.moved_levels("low", (2.0, 5.0), 1.0) == (3.0, 5.0)
    assert bar.moved_levels("low", (2.0, 5.0), 9.0) == (5.0, 5.0)
    assert bar.moved_levels("high", (2.0, 5.0), -1.0) == (2.0, 4.0)
    assert bar.moved_levels("high", (2.0, 5.0), -9.0) == (2.0, 2.0)


def test_the_mouse_moves_a_level_by_what_its_pixels_are_on_the_axis():
    assert bar.level_change(20, VIEW, BOX) == -10.0  # down the screen: lower
    assert bar.level_change(-2, VIEW, BOX) == 1.0
    assert bar.level_change(5, VIEW, frame.Box(0, 0, 10, 0)) == 0.0


def test_the_wheel_zooms_around_the_level_under_the_mouse():
    lo, hi = bar.zoomed_about(VIEW, 60, 1, BOX)  # the pixel row of level 75
    assert 0.0 < lo < 75.0 < hi < 100.0
    assert (75.0 - lo) / (hi - lo) == pytest.approx(0.75)
    out = bar.zoomed_about(VIEW, 60, -1, BOX)
    assert out[0] < 0.0 and out[1] > 100.0


def test_a_drag_with_the_right_button_zooms_around_the_level_that_was_pressed():
    lo, hi = bar.zoomed_by_drag(VIEW, 60, 30, BOX)  # pressed at the pixel row of level 75, dragged up
    assert hi - lo == pytest.approx(100.0 * 1.02**-30) and (75.0 - lo) / (hi - lo) == pytest.approx(0.75)
    out = bar.zoomed_by_drag(VIEW, 60, -30, BOX)
    assert out[1] - out[0] == pytest.approx(100.0 * 1.02**30)


def test_a_range_is_padded_by_a_share_of_its_length():
    assert bar.padded(10.0, 20.0, 0.1) == (9.0, 21.0) and bar.padded(10.0, 20.0, 0) == (10.0, 20.0)


def test_the_room_for_the_numbers_grows_at_once_and_shrinks_only_with_room_to_spare():
    assert bar.room_for([12.0, 29.2], 20.0, slack=10) == 30.0  # whole pixels: what is drawn beside it stays sharp
    assert bar.room_for([12.0, 14.0], 20.0, slack=10) == 20.0  # 6 spare: stays
    assert bar.room_for([9.0], 20.0, slack=10) == 9.0
    assert bar.room_for([], 20.0, slack=10) == 0.0


def test_the_strip_has_the_last_colour_at_the_top():
    table = np.array([[1, 2, 3], [4, 5, 6], [7, 8, 9]], dtype=np.uint8)
    assert bar.strip(table) == bytes([7, 8, 9, 4, 5, 6, 1, 2, 3])
    with_alpha = np.array([[1, 2, 3, 255], [4, 5, 6, 255]], dtype=np.uint8)
    assert bar.strip(with_alpha) == bytes([4, 5, 6, 1, 2, 3])


# ---- numbers written in full ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("view", "texts"),
    [
        ((0.0, 50000.0), ("0", "10000", "20000", "30000", "40000", "50000")),
        ((0.0, 5e6), ("0", "1e+06", "2e+06", "3e+06", "4e+06", "5e+06")),
        ((0.0, 0.005), ("0", "0.001", "0.002", "0.003", "0.004", "0.005")),
        ((0.0, 0.0005), ("0", "0.0001", "0.0002", "0.0003", "0.0004", "0.0005")),
        ((-2.0, 2.0), ("-2", "-1", "0", "1", "2")),
    ],
)
def test_an_axis_without_room_for_a_scale_writes_its_numbers_in_full(view, texts):
    assert frame.numbers(view, 200, 40, plain=True) == texts
    shown = frame.axis(view, 200, 40, plain=True)
    assert shown.scale == "" and [float(tick.text) for tick in shown.ticks if tick.text] == pytest.approx(
        [tick.value for tick in shown.ticks if tick.text], abs=1e-12
    )
    marks = frame.left_marks(view, BOX, 40, 6, 3, 4, plain=True)
    assert marks.scale == "" and tuple(label.text for label in marks.labels) == texts


def test_the_other_axes_still_take_the_power_of_ten_out_of_their_numbers():
    assert frame.axis((0.0, 50000.0), 200, 40).scale == "x1e+03"
    assert frame.numbers((0.0, 50000.0), 200, 40) == ("0", "10", "20", "30", "40", "50")


@pytest.mark.parametrize("value", [1e20, -1e20, 2.0**53, 0.0, 1e-30])
def test_a_slice_of_one_value_has_a_histogram_however_large_the_value(value):
    """Adding 1 to 1e20 gives 1e20 again: numpy cannot count between two equal ends."""
    levels, shares = need(bar.level_histogram(np.full((4, 4), value, np.float32)))
    assert levels[0] == np.float32(value) and levels[-1] > levels[0] and shares.max() == 1.0


def test_values_too_close_to_count_between_them_have_a_histogram():
    image = np.array([[1e20, np.nextafter(1e20, np.inf)]])
    levels, shares = need(bar.level_histogram(image))
    assert levels[0] == 1e20 and shares.max() == 1.0
