# SPDX-License-Identifier: Apache-2.0
"""The pane on data in which no axis is numbered from 0 (see ``fakes.SHIFTED``): what it says about a pixel must
be about the bin that the pixel shows."""

import pytest

from fakes import SHIFTED, FakeScanner, ShiftedProjData, make_fake_stir, shifted_value
from helpers import need
from pet_projection_data_visualization.model import ProjDataset, SliceMode
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway
from pet_projection_data_visualization.viewmodel import ImageType, LineMode, ProjectionPaneViewModel
from pet_projection_data_visualization.viewmodel.scanner_card import view_angle


@pytest.fixture
def pane() -> ProjectionPaneViewModel:
    pd = ShiftedProjData(scanner=FakeScanner())
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))))
    return pane


@pytest.mark.parametrize("mode", list(ImageType))
@pytest.mark.parametrize("segment", SHIFTED.segments)
def test_the_readout_and_the_tof_profile_are_of_the_bin_under_the_cursor(
    pane: ProjectionPaneViewModel, segment: int, mode: ImageType
):
    pane.set_slice_mode(mode)
    pane.set_value("segment", segment)
    image = need(pane.image)
    rows, cols = image.data.shape
    seen = set()
    for row in range(rows):
        for col in range(cols):
            pane.hover_at(image.x0 + 0.5 + col, image.y0 + 0.5 + row)
            lines = dict(pane.readout)
            names = ("Segment", "View", "Axial", "Tangential")
            lor = tuple(int(lines[name]) for name in names)
            seen.add(lor)
            assert float(lines["Value"]) == image.data[row, col] == shifted_value(*lor, tof=int(lines["TOF bin"]))
            profile = need(pane.tof_profile)
            assert profile.x == tuple(SHIFTED.tof_bins)
            assert profile.y == tuple(shifted_value(*lor, tof=k) for k in SHIFTED.tof_bins)
    assert len(seen) == rows * cols


@pytest.mark.parametrize("line", [LineMode.ROW, LineMode.COLUMN])
@pytest.mark.parametrize("mode", list(ImageType))
@pytest.mark.parametrize("segment", SHIFTED.segments)
def test_the_line_profile_is_the_row_or_column_under_the_cursor(
    pane: ProjectionPaneViewModel, segment: int, mode: ImageType, line: LineMode
):
    pane.set_slice_mode(mode)
    pane.set_value("segment", segment)
    pane.set_show_line_profile(True)
    pane.set_line_mode(line)
    image = need(pane.image)
    pane.hover_at(image.x0 + 0.5 + 2, image.y0 + 0.5 + 1)
    values, first = (image.data[1], image.x0) if line is LineMode.ROW else (image.data[:, 2], image.y0)
    profile = need(pane.line_profile)
    assert profile.y == tuple(values)
    assert profile.x == tuple(first + 0.5 + i for i in range(len(values)))
    left, top, right, bottom = image.x0, image.y0, image.x0 + image.data.shape[1], image.y0 + image.data.shape[0]
    across, down = (left, top + 1.5, right, top + 1.5), (left + 2.5, top, left + 2.5, bottom)
    assert profile.path == (across if line is LineMode.ROW else down)


def test_the_angle_is_that_of_the_view_on_screen_or_of_the_frozen_lor(pane: ProjectionPaneViewModel):
    info, sel = need(pane._dataset).info, need(pane._selection)
    phi = need(info.geometry).phi
    for i, view in enumerate(range(SHIFTED.min_view, SHIFTED.max_view + 1)):
        viewgram = sel.with_slice_mode(SliceMode.VIEWGRAM).with_value(info, "view", view)
        assert view_angle(info, viewgram, None) == phi[i]
        assert view_angle(info, sel, {"view": view}) == phi[i]
