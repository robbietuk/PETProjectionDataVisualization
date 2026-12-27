# SPDX-License-Identifier: Apache-2.0
"""The log display changes the picture only: every number beside it stays in counts."""

import numpy as np
import pytest

from fakes import small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.viewmodel import ImageType, LineMode, ProjectionPaneViewModel, TofDisplay


def _pane(tof_mode: TofDisplay, line_mode: LineMode) -> ProjectionPaneViewModel:
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_tof_mode(tof_mode)
    pane.set_line_mode(line_mode)
    pane.set_show_tof_overlay(True)
    return pane


def _numbers(pane: ProjectionPaneViewModel) -> dict[str, object]:
    """Everything the pane says in counts, by the name of its view-model property."""
    return {
        "metrics": pane.metrics,
        "info_text": pane.info_text,
        "readout": pane.readout,
        "pixel_text": pane.pixel_text,
        "tof_profile": need(pane.tof_profile),
        "line_profile": need(pane.line_profile),
    }


def _hover_at_the_largest_count(*panes: ProjectionPaneViewModel) -> None:
    """The cursor on the pixel that differs most from its logarithm, the same one in every pane."""
    image = need(panes[-1].image)
    row, col = np.unravel_index(np.argmax(image.data), image.data.shape)
    for pane in panes:
        pane.hover_at(image.x0 + 0.5 + float(col), image.y0 + 0.5 + float(row))


@pytest.mark.parametrize("line_mode", list(LineMode))
@pytest.mark.parametrize("tof_mode", list(TofDisplay))
def test_the_log_display_changes_the_picture_but_no_number(tof_mode: TofDisplay, line_mode: LineMode):
    pane, in_counts = _pane(tof_mode, line_mode), _pane(tof_mode, line_mode)
    _hover_at_the_largest_count(pane, in_counts)

    pane.set_log_display(True)  # the cursor rests on the image
    counts = need(in_counts.image).data
    assert np.allclose(need(pane.image).data, np.log1p(counts)) and not np.allclose(need(pane.image).data, counts)
    assert _numbers(pane) == _numbers(in_counts)

    for each in (pane, in_counts):
        each.set_slice_mode(ImageType.VIEWGRAM)  # another slice and another LOR, read with the log display on
    _hover_at_the_largest_count(pane, in_counts)
    assert _numbers(pane) == _numbers(in_counts)

    pane.set_log_display(False)
    assert _numbers(pane) == _numbers(in_counts)
