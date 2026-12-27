# SPDX-License-Identifier: Apache-2.0
"""The cursor readout of #36 (phase 4): its lines, without Qt."""

from fakes import non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.viewmodel import (
    ImageType,
    ProjectionPaneViewModel,
    TofDisplay,
)


def _pane(source):
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source))
    return pane


def test_the_readout_names_every_index_of_the_bin_and_its_value():
    pane = _pane(small_demo())
    assert pane.readout == ()
    pane.hover_at(-7.0, 3.0)  # sinogram: x tangential, y view
    lines = dict(pane.readout)
    sel = pane._selection
    assert list(lines) == ["Segment", "View", "Axial", "Tangential", "TOF bin", "Value"]
    assert (lines["Segment"], lines["View"], lines["Axial"], lines["Tangential"]) == (
        str(need(sel).segment),
        "3",
        str(need(sel).axial),
        "-7",
    )
    assert lines["TOF bin"] == str(need(sel).tof)
    value = need(pane._dataset).slice(need(sel)).data[3, 0]
    assert lines["Value"] == f"{value:.6g}"
    pane.set_tof_mode(TofDisplay.SUM)
    assert dict(pane.readout)["TOF"] == "Sum of 5 bins"
    pane.hover_leave()
    assert pane.readout == ()


def test_the_readout_follows_the_image_type():
    pane = _pane(small_demo())
    pane.set_slice_mode(ImageType.TANGENTIAL)  # x axial, y view
    pane.hover_at(2.0, 5.0)
    lines = dict(pane.readout)
    assert (
        lines["Axial"] == "2" and lines["View"] == "5" and lines["Tangential"] == str(need(pane._selection).tangential)
    )


def test_non_tof_data_has_no_tof_line_and_off_image_clears_it():
    pane = _pane(non_tof_source())
    pane.hover_at(0.0, 0.0)
    assert "TOF bin" not in dict(pane.readout) and "TOF" not in dict(pane.readout)
    pane.hover_at(1000.0, 1000.0)
    assert pane.readout == ()
