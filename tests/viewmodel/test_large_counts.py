# SPDX-License-Identifier: Apache-2.0
"""Whole-number counts are shown with every digit wherever float32, which the pixels are, holds them exactly."""

import numpy as np
import pytest

from helpers import need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import ProjectionPaneViewModel, TofDisplay, formatting


def _pane(*tof_bins: list[float]) -> ProjectionPaneViewModel:
    """A pane showing one row of pixels (one view, one axial position) for every TOF bin."""
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(ArraySource({0: np.array(tof_bins, dtype=np.float32)[:, None, None, :]})))
    return pane


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.0, "0"),
        (-1234573.0, "-1234573"),
        (2.0**24, "16777216"),
        (2.0**24 + 2, "1.67772e+07"),  # float32 skips whole numbers up here
        (0.1234567, "0.123457"),
        (2.5e-8, "2.5e-08"),
        (1234573.5, "1.23457e+06"),
        (float("nan"), "nan"),
        (float("inf"), "inf"),
    ],
)
def test_whole_counts_are_exact_and_other_numbers_have_six_digits(value: float, text: str):
    assert formatting.format_count(value) == text


def test_neighbouring_pixels_with_large_counts_show_their_own_numbers():
    pane = _pane([1234573, 1234574])
    shown = []
    for tangential in (-1, 0):
        pane.hover_at(tangential, 0.0)
        shown.append(dict(pane.readout)["Value"])
        assert pane.pixel_text.endswith(f":  {shown[-1]}")
    assert shown == ["1234573", "1234574"]


def test_the_slice_information_shows_large_counts_exactly():
    text = _pane([1234572, 1234574]).info_text
    assert "min / max:   1234572 / 1234574\n" in text
    assert "mean / std:  1234573 / 1\n" in text
    assert "sum:         2469146\n" in text


@pytest.mark.parametrize(
    ("pixels", "total"),
    [
        ([2.0**24, 2.0**24 - 1], "33554431"),
        ([2.0**24 + 2, 1.0], "1.67772e+07"),
        ([-(2.0**24) - 2, 1.0], "-1.67772e+07"),
    ],
)
def test_the_sum_of_a_slice_is_exact_only_while_every_pixel_is(pixels: list[float], total: str):
    assert f"sum:         {total}\n" in _pane(pixels).info_text


def test_the_tof_profile_gives_the_same_large_count_as_the_image():
    pane = _pane([1234573], [1000001])
    pane.set_tof_mode(TofDisplay.SUM)
    pane.hover_at(0.0, 0.0)
    assert dict(pane.readout)["Value"] == "2234574"
    profile = need(pane.tof_profile)
    assert profile.title.endswith("(sum 2234574)") and "Sum: 2234574)" in profile.context
