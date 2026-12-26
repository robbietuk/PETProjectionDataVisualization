# SPDX-License-Identifier: Apache-2.0
"""The cursor readout of #36 (phase 4): its lines and the corner it floats in, without Qt."""

import numpy as np
import pytest

from fakes import non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset, SliceMode, TofMode
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import Corner, ProjectionPaneViewModel, readout_corner
from pet_projection_data_visualization.viewmodel.readout import DEFAULT_CORNER, near_corner, near_for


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


def _pane(source):
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source))
    return pane


def test_the_readout_names_every_index_of_the_bin_and_its_value():
    pane = _pane(small_demo())
    assert pane.readout == () and pane.readout_corner is DEFAULT_CORNER
    pane.hover_at(-7.0, 3.0)  # sinogram: x tangential, y view
    lines = dict(pane.readout)
    sel = pane.selection
    assert list(lines) == ["Segment", "View", "Axial", "Tangential", "TOF bin", "Value"]
    assert (lines["Segment"], lines["View"], lines["Axial"], lines["Tangential"]) == (
        str(need(sel).segment),
        "3",
        str(need(sel).axial),
        "-7",
    )
    assert lines["TOF bin"] == str(need(sel).tof)
    value = need(pane.dataset).slice(need(sel)).data[3, 0]
    assert lines["Value"] == f"{value:.6g}"
    pane.set_tof_mode(TofMode.SUM)
    assert dict(pane.readout)["TOF"] == "Sum of 5 bins"
    pane.hover_leave()
    assert pane.readout == ()


def test_the_readout_follows_the_image_type():
    pane = _pane(small_demo())
    pane.set_slice_mode(SliceMode.TANGENTIAL)  # x axial, y view
    pane.hover_at(2.0, 5.0)
    lines = dict(pane.readout)
    assert (
        lines["Axial"] == "2" and lines["View"] == "5" and lines["Tangential"] == str(need(pane.selection).tangential)
    )


def test_non_tof_data_has_no_tof_line_and_off_image_clears_it():
    pane = _pane(non_tof_source())
    pane.hover_at(0.0, 0.0)
    assert "TOF bin" not in dict(pane.readout) and "TOF" not in dict(pane.readout)
    pane.hover_at(1000.0, 1000.0)
    assert pane.readout == ()


def test_the_readout_moves_away_from_the_cursor():
    pane = _pane(small_demo())
    im = pane.image
    pane.hover_at(need(im).x0 + 0.95 * need(im).width, need(im).y0 + 0.05 * need(im).height)  # top right of the image
    assert pane.readout_corner is Corner.TOP_LEFT
    pane.hover_at(need(im).x0 + 0.5 * need(im).width, need(im).y0 + 0.5 * need(im).height)
    assert pane.readout_corner is Corner.TOP_LEFT
    pane.show_dataset(ProjDataset(small_demo()))  # a new data set starts afresh
    assert pane.readout_corner is DEFAULT_CORNER


def test_a_large_readout_moves_away_earlier_and_never_fails_on_a_tiny_image():
    assert near_for((0.1, 0.2)) == (0.4, 0.4) and near_for((0.7, 0.2)) == (0.7, 0.4)
    near = near_for((0.7, 0.3))
    assert readout_corner(Corner.TOP_RIGHT, 0.35, 0.1, near) is Corner.BOTTOM_RIGHT  # both top corners are close
    near = near_for((0.9, 0.9))
    assert readout_corner(Corner.TOP_RIGHT, 0.6, 0.3, near) is Corner.BOTTOM_LEFT  # the farthest one


def test_neighbouring_pixels_with_large_counts_show_their_own_numbers():
    pane = _pane(ArraySource({0: np.array([[[1234573, 1234574]]], dtype=np.float32)}))  # one view, one axial position
    shown = []
    for tangential in (-1, 0):
        pane.hover_at(tangential, 0.0)
        shown.append(dict(pane.readout)["Value"])
        assert pane.pixel_text.endswith(f":  {shown[-1]}")
    assert shown == ["1234573", "1234574"]
    assert "min / max:   1234573 / 1234574\n" in pane.info_text and "sum:         2469147\n" in pane.info_text


def test_the_tof_profile_gives_the_same_large_count_as_the_image():
    bins = np.array([1234573, 1000001], dtype=np.float32).reshape(2, 1, 1, 1)
    pane = _pane(ArraySource({0: bins}))
    pane.set_tof_mode(TofMode.SUM)
    pane.hover_at(0.0, 0.0)
    assert dict(pane.readout)["Value"] == "2234574"
    profile = need(pane.tof_profile)
    assert profile.title.endswith("(sum 2234574)") and "Sum: 2234574)" in profile.context
