# SPDX-License-Identifier: Apache-2.0
"""NaN and infinite values are left out of the statistics, and the viewer says how many there are."""

import numpy as np

from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import LevelMode, ProjectionPaneViewModel


def _pane(*axial: list[list[float]]) -> ProjectionPaneViewModel:
    """A pane showing the middle axial position of ``axial``, each a sinogram of (view, tangential) values."""
    pane = ProjectionPaneViewModel()
    data = np.array(axial, dtype=np.float32).transpose(1, 0, 2)  # (view, axial, tangential)
    pane.show_dataset(ProjDataset(ArraySource({0: data})))
    return pane


BAD = [[np.inf, np.inf], [np.nan, np.nan], [1.0, 1.0]]
GOOD = [[0.0, 1.0], [1.0, 1.0], [1.0, 1.0]]


def test_a_slice_says_how_many_values_are_not_finite():
    pane = _pane(BAD)
    assert "4 not finite" in pane.context
    assert "not finite:  4 of 6  (left out)" in pane.info_text.splitlines()


def test_a_slice_without_a_finite_value_says_so_too():
    pane = _pane([[np.nan, np.inf]])
    assert "2 not finite" in pane.context
    assert "not finite:  2 of 2 " in pane.info_text


def test_a_finite_slice_does_not_mention_them():
    pane = _pane(GOOD)
    assert not any("finite" in chip for chip in pane.context)
    assert "finite" not in pane.info_text


def test_the_count_follows_the_slice():
    pane = _pane(BAD, GOOD)
    seen = []
    for axial in (0, 1, 0):
        pane.set_value("axial", axial)
        seen.append("4 not finite" in pane.context)
    assert seen == [True, False, True]


def test_the_count_is_shown_beside_the_other_chips():
    pane = _pane(BAD, GOOD)
    pane.set_value("axial", 1)
    pane.set_level_mode(LevelMode.LOCKED)
    pane.set_value("axial", 0)
    assert pane.context[-2].startswith("Levels locked") and pane.context[-1] == "4 not finite"
    pane.set_level_mode(LevelMode.ADAPTIVE)
    pane.set_log_display(True)
    assert pane.context[-2:] == ("log(1 + x)", "4 not finite")
