# SPDX-License-Identifier: Apache-2.0
"""Which corner of the image the cursor readout floats in (#36, phase 4): pure Python, runs without Qt."""

import pytest

from pet_projection_data_visualization.view.readout import Corner, near_corner, near_for, readout_corner


@pytest.mark.parametrize(
    ("corner", "fx", "fy", "near"),
    [
        (Corner.TOP_RIGHT, 0.9, 0.1, True),
        (Corner.TOP_RIGHT, 0.1, 0.1, False),
        (Corner.TOP_RIGHT, 0.9, 0.9, False),
        (Corner.TOP_LEFT, 0.1, 0.1, True),
        (Corner.BOTTOM_LEFT, 0.0, 1.0, True),
        (Corner.BOTTOM_RIGHT, 1.0, 1.0, True),
        (Corner.BOTTOM_RIGHT, 0.5, 0.9, False),
        (Corner.TOP_RIGHT, 1.2, 0.1, False),  # off the image: never near
    ],
)
def test_near_corner(corner, fx, fy, near):
    assert near_corner(corner, fx, fy) is near


def test_the_readout_stays_put_until_the_cursor_comes_close():
    assert readout_corner(Corner.TOP_RIGHT, 0.5, 0.5) is Corner.TOP_RIGHT
    assert readout_corner(Corner.TOP_RIGHT, None, None) is Corner.TOP_RIGHT
    assert readout_corner(Corner.TOP_RIGHT, 0.95, 0.05) is Corner.TOP_LEFT  # same edge, other side
    assert readout_corner(Corner.TOP_LEFT, 0.95, 0.05) is Corner.TOP_LEFT  # not close to where it is now
    assert readout_corner(Corner.TOP_LEFT, 0.05, 0.05) is Corner.TOP_RIGHT
    assert readout_corner(Corner.BOTTOM_LEFT, 0.1, 0.9) is Corner.TOP_RIGHT


@pytest.mark.parametrize(("fx", "fy"), [(x / 10, y / 10) for x in range(11) for y in range(11)])
def test_the_new_corner_is_never_near_the_cursor(fx, fy):
    for corner in Corner:
        assert not near_corner(readout_corner(corner, fx, fy), fx, fy)


def test_a_large_readout_moves_away_earlier_and_never_fails_on_a_tiny_image():
    assert near_for((0.1, 0.2)) == (0.4, 0.4) and near_for((0.7, 0.2)) == (0.7, 0.4)
    near = near_for((0.7, 0.3))
    assert readout_corner(Corner.TOP_RIGHT, 0.35, 0.1, near) is Corner.BOTTOM_RIGHT  # both top corners are close
    near = near_for((0.9, 0.9))
    assert readout_corner(Corner.TOP_RIGHT, 0.6, 0.3, near) is Corner.BOTTOM_LEFT  # the farthest one
