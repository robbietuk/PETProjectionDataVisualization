# SPDX-License-Identifier: Apache-2.0
"""What the pane says while the profiles are frozen at an LOR of another slice than the one on screen (#514)."""

from __future__ import annotations

import pytest

from fakes import small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.viewmodel import LineMode, ProjectionPaneViewModel


@pytest.mark.parametrize(
    ("changes", "here", "there"),
    [
        ({"axial": 3}, "axial 3", "axial 2"),
        ({"segment": 1}, "segment 1", "segment 0"),
        ({"segment": 1, "axial": 3}, "segment 1, axial 3", "segment 0, axial 2"),
    ],
)
def test_the_line_profile_says_when_it_is_of_another_slice_than_the_frozen_lor(changes, here, there):
    """The TOF plot stays with the frozen LOR, the line profile follows the slices: the captions tell them apart (#514)."""
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_value("axial", 2)
    pane.click_at(-3.0, 4.0)
    own = need(pane.line_profile).title
    assert not pane.frozen_elsewhere and "frozen" not in own
    for dim, value in changes.items():
        pane.set_value(dim, value)
    assert pane.frozen_elsewhere
    assert need(pane.line_profile).title == f"{own} of {here} (frozen: {there})"
    pane.set_line_mode(LineMode.FREE)
    assert "frozen" not in need(pane.line_profile).title  # the free line has nothing to do with the LOR
    pane.set_line_mode(LineMode.ROW)
    pane.set_value("segment", 0)
    pane.set_value("axial", 2)
    assert not pane.frozen_elsewhere and need(pane.line_profile).title == own
    pane.set_value("axial", 3)
    pane.release_freeze()
    assert not pane.frozen_elsewhere
