# SPDX-License-Identifier: Apache-2.0
"""Data in which no axis is numbered from 0 and each segment has its own axial numbers (see ``fakes.SHIFTED``).
Every value names its own bin, so a wrong offset shows as the value of another one."""

import numpy as np
import pytest

from fakes import SHIFTED, CountingSource, SinogramCountingSource, shifted_source, shifted_value
from pet_projection_data_visualization.model import DIMENSIONS, ProjDataset, Selection, SliceMode, TofMode

SEGMENTS = list(SHIFTED.segments)
VIEWS = range(SHIFTED.min_view, SHIFTED.max_view + 1)
TANGENTIALS = range(SHIFTED.min_tangential, SHIFTED.max_tangential + 1)


def axials(segment: int) -> range:
    first, last = SHIFTED.axial_range(segment)
    return range(first, last + 1)


def in_segment(segment: int) -> Selection:
    return Selection.initial(SHIFTED).with_value(SHIFTED, "segment", segment)


@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", SEGMENTS)
def test_every_pixel_of_every_slice_is_the_bin_it_is_labelled_as(segment, mode):
    ds, start = ProjDataset(shifted_source()), in_segment(segment).with_slice_mode(mode)
    fixed = start.active_dimension
    lo, hi = start.range(SHIFTED, fixed)
    for number in range(lo, hi + 1):
        sel = start.with_value(SHIFTED, fixed, number)
        image = ds.slice(sel)
        for (row, col), value in np.ndenumerate(image.data):
            bins = {"segment": segment, "tof": sel.tof, fixed: number, **image.indices_at(row, col)}
            assert value == shifted_value(**bins)


@pytest.mark.parametrize("cached", ["nothing", "one TOF bin", "all TOF bins"])
@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("wrap", [SinogramCountingSource, CountingSource], ids=["reads slices", "reads segments only"])
@pytest.mark.parametrize("segment", SEGMENTS)
def test_the_tof_profile_of_every_lor_is_its_own(segment, wrap, mode, cached):
    ds = ProjDataset(wrap(shifted_source()), cache_bytes=None if cached == "all TOF bins" else 0)
    if cached != "nothing":
        for k in SHIFTED.tof_bins if cached == "all TOF bins" else [-3]:
            ds.segment_array(segment, TofMode.BIN, k)
    for view in VIEWS:
        for axial in axials(segment):
            for t in TANGENTIALS:
                want = [shifted_value(segment, view, axial, t, k) for k in SHIFTED.tof_bins]
                assert ds.tof_profile(segment, view, axial, t, mode).tolist() == want


@pytest.mark.parametrize("cache_bytes", [None, 0])
@pytest.mark.parametrize("wrap", [SinogramCountingSource, CountingSource], ids=["reads slices", "reads segments only"])
@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", SEGMENTS)
def test_the_slices_of_all_tof_bins_are_those_of_each_bin(segment, mode, wrap, cache_bytes):
    ds, sel = ProjDataset(wrap(shifted_source()), cache_bytes), in_segment(segment).with_slice_mode(mode)
    slices = list(ds.tof_slices(sel, ds.slice(sel)))
    assert len(slices) == SHIFTED.num_tof_bins
    for k, image in zip(SHIFTED.tof_bins, slices, strict=True):
        # not from ``ds``: a wrong bin that it put in its cache would be on both sides
        want = ProjDataset(shifted_source()).slice(sel.with_value(SHIFTED, "tof", k))
        np.testing.assert_array_equal(image.data, want.data)


@pytest.mark.parametrize("segment", SEGMENTS)
@pytest.mark.parametrize("dim", ["view", "axial", "tangential"])
def test_the_tof_profile_of_an_lor_just_outside_is_refused(segment, dim):
    ds, sel = ProjDataset(shifted_source()), in_segment(segment)
    lo, hi = sel.range(SHIFTED, dim)
    for number in (lo - 1, hi + 1):
        view, axial, tangential = (number if d == dim else sel.get(d) for d in ("view", "axial", "tangential"))
        with pytest.raises(ValueError, match=f"{dim} {number} is outside {lo}..{hi}"):
            ds.tof_profile(segment, view, axial, tangential)


def test_the_first_tof_bin_is_read_if_none_is_asked_for():
    ds = ProjDataset(shifted_source())
    np.testing.assert_array_equal(ds.segment_array(0), ds.segment_array(0, TofMode.BIN, SHIFTED.min_tof))


def test_the_first_selection_is_in_the_middle_of_each_range():
    sel = Selection.initial(SHIFTED)
    assert {dim: sel.get(dim) for dim in DIMENSIONS} == {
        "segment": 0,
        "axial": 6,  # of 5..8
        "view": 4,  # of 3..6
        "tangential": 0,
        "tof": -3,  # of -4..-2
    }


@pytest.mark.parametrize(
    ("segment", "dim", "lowest", "highest"),
    [
        (0, "segment", -1, 1),
        (-1, "axial", 2, 4),
        (0, "axial", 5, 8),
        (1, "axial", -4, -2),
        (0, "view", 3, 6),
        (0, "tangential", -1, 3),
        (0, "tof", -4, -2),
    ],
)
def test_a_number_is_kept_in_its_own_range(segment, dim, lowest, highest):
    sel = in_segment(segment)
    assert sel.with_value(SHIFTED, dim, -100).get(dim) == lowest
    assert sel.with_value(SHIFTED, dim, 100).get(dim) == highest


def test_the_axial_number_moves_into_the_range_of_a_new_segment():
    sel = Selection.initial(SHIFTED)
    seen = []
    for segment in (1, 0, -1, 1, -1):
        sel = sel.with_value(SHIFTED, "segment", segment)
        assert sel.is_valid_for(SHIFTED)
        seen.append(sel.axial)
    assert seen == [-2, 5, 4, -2, 2]
