# SPDX-License-Identifier: Apache-2.0
"""``StirProjDataSource`` / ``open_stir_source``: handle -> model source, using fake gateways only."""

import numpy as np
import pytest

from fakes import FakeGateway, FakeHandle, FakeProjData, make_fake_stir, non_tof_source, small_demo
from pet_projection_data_visualization.model import GeometryNote, ProjDataset, Selection, SliceMode, TofMode
from pet_projection_data_visualization.stir_interface import StirProjDataSource, open_stir_source
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway


def test_info_maps_layout_and_metadata():
    base = small_demo()
    src = StirProjDataSource(FakeHandle(base, name="a.hs", meta={"scanner": "X"}))
    i, j = src.info, base.info
    assert i.name == "a.hs" and i.extra == {"scanner": "X"}
    for field in (
        "min_segment",
        "max_segment",
        "min_view",
        "max_view",
        "min_tangential",
        "max_tangential",
        "min_tof",
        "max_tof",
        "axial_ranges",
    ):
        assert getattr(i, field) == getattr(j, field)


def test_get_segment_delegates_to_handle():
    base = small_demo()
    h = FakeHandle(base)
    src = StirProjDataSource(h)
    np.testing.assert_array_equal(src.get_segment(1, 3), base.get_segment(1, 3))
    assert h.reads == 1


def test_get_sinogram_is_that_axial_position_of_the_segment():
    pd = FakeProjData()  # random values, and bins from -1: a swapped index or a turned sign shows
    src = open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))
    for (segment, tof_bin), data in pd.data.items():
        for axial in range(data.shape[1]):
            np.testing.assert_array_equal(src.get_sinogram(segment, axial, tof_bin), data[:, axial])


def test_get_viewgram_is_that_view_of_the_segment():
    pd = FakeProjData()
    src = open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))
    for (segment, tof_bin), data in pd.data.items():
        for view in range(data.shape[0]):
            np.testing.assert_array_equal(src.get_viewgram(segment, view, tof_bin), data[view])


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_tof_profile_read_by_sinogram_or_viewgram_has_the_counts_of_the_segments(slice_mode):
    pd = FakeProjData()
    src = open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))
    for segment in src.info.segments:
        for axial in range(pd.data[(segment, 0)].shape[1]):
            profile = ProjDataset(src).tof_profile(segment, 3, axial, -1, slice_mode)  # nothing cached
            np.testing.assert_array_equal(profile, [pd.data[(segment, k)][3, axial, 2] for k in (-1, 0, 1)])


def test_info_does_not_alias_handle_metadata():
    h = FakeHandle(small_demo(), meta={"k": "v"})
    src = StirProjDataSource(h)
    h._meta["k"] = "changed"
    assert src.info.extra == {"k": "v"}


def test_open_stir_source_dispatches_path_vs_object():
    gw = FakeGateway()
    open_stir_source("a.hs", gateway=gw)
    open_stir_source(object(), gateway=gw)
    assert gw.opened == ["a.hs"] and len(gw.wrapped) == 1


def test_open_stir_source_accepts_pathlike(tmp_path):
    gw = FakeGateway()
    open_stir_source(tmp_path / "b.hs", gateway=gw)
    assert gw.opened == [str(tmp_path / "b.hs")]


def test_open_errors_propagate():
    with pytest.raises(OSError, match="missing"):
        open_stir_source("missing.hs", gateway=FakeGateway())


def test_adapter_feeds_the_model_end_to_end():
    src = open_stir_source("a.hs", gateway=FakeGateway(small_demo()))
    ds = ProjDataset(src)
    img = ds.slice(Selection.initial(ds.info).with_tof_mode(TofMode.SUM))
    assert img.shape == (12, 15) and img.data.sum() > 0


def test_geometry_is_passed_on():
    base = small_demo()
    assert StirProjDataSource(FakeHandle(base)).info.geometry == base.info.geometry


def test_the_note_is_passed_on_when_there_is_no_geometry():
    h = FakeHandle(non_tof_source())
    h.geometry = lambda: GeometryNote.UNREADABLE
    info = StirProjDataSource(h).info
    assert info.geometry is None and info.geometry_note is GeometryNote.UNREADABLE


def test_a_file_is_named_without_its_folder_and_keeps_its_path():
    info = open_stir_source("/data/hospital/scan_a.hs", gateway=FakeGateway()).info
    assert info.name == "scan_a.hs" and info.path == "/data/hospital/scan_a.hs"


def test_an_object_has_no_path():
    info = open_stir_source(object(), gateway=FakeGateway()).info
    assert info.name == "wrapped" and info.path == ""
