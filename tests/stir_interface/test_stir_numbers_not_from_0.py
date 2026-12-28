# SPDX-License-Identifier: Apache-2.0
"""STIR data in which no axis is numbered from 0 and each segment has its own axial numbers (see ``fakes.SHIFTED``)."""

import math
import warnings

import numpy as np
import pytest

from fakes import SHIFTED, FakeProjDataInfo, FakeScanner, ShiftedProjData, make_fake_stir, shifted_value
from helpers import need
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway


def opened(pd: ShiftedProjData):
    return open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))


def test_the_numbers_are_those_of_stir():
    info = opened(ShiftedProjData()).info
    assert (info.min_segment, info.max_segment) == (-1, 1)
    assert (info.min_view, info.max_view) == (3, 6)
    assert (info.min_tangential, info.max_tangential) == (-1, 3)
    assert (info.min_tof, info.max_tof) == (-4, -2)
    assert info.axial_ranges == {-1: (2, 4), 0: (5, 8), 1: (-4, -2)}


@pytest.mark.parametrize("tof", SHIFTED.tof_bins)
@pytest.mark.parametrize("segment", SHIFTED.segments)
def test_every_value_read_is_that_of_its_own_bin(segment, tof):
    source = opened(ShiftedProjData())
    first, last = SHIFTED.axial_range(segment)
    views, axials = range(SHIFTED.min_view, SHIFTED.max_view + 1), range(first, last + 1)
    tangentials = range(SHIFTED.min_tangential, SHIFTED.max_tangential + 1)

    def value(view, axial, tangential):
        return shifted_value(segment, view, axial, tangential, tof)

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # the check of the axis order must be able to run
        whole = source.get_segment(segment, tof)
    np.testing.assert_array_equal(whole, [[[value(v, a, t) for t in tangentials] for a in axials] for v in views])
    for axial in axials:
        sinogram = source.get_sinogram(segment, axial, tof)
        np.testing.assert_array_equal(sinogram, [[value(v, axial, t) for t in tangentials] for v in views])
    for view in views:
        viewgram = source.get_viewgram(segment, view, tof)
        np.testing.assert_array_equal(viewgram, [[value(view, a, t) for t in tangentials] for a in axials])


def test_numbers_just_outside_never_reach_stir(monkeypatch: pytest.MonkeyPatch):
    pd = ShiftedProjData()
    source = opened(pd)
    for method in ("get_segment_by_view", "get_sinogram", "get_viewgram"):
        monkeypatch.setattr(pd, method, lambda *_args: pytest.fail("STIR was asked for a bin that does not exist"))
    for view in (2, 7):
        with pytest.raises(IndexError, match=f"view {view} is outside 3..6"):
            source.get_viewgram(0, view, -3)
    for segment, (first, last) in SHIFTED.axial_ranges.items():
        for axial in (first - 1, last + 1):
            with pytest.raises(IndexError, match=f"axial position {axial} is outside {first}..{last}"):
                source.get_sinogram(segment, axial, -3)
    for tof in (-5, -1):
        with pytest.raises(IndexError, match=f"TOF bin {tof} is outside -4..-2"):
            source.get_segment(0, tof)


def test_the_geometry_is_that_of_the_same_numbers():
    info = opened(ShiftedProjData(scanner=FakeScanner())).info
    g = need(info.geometry)
    assert info.geometry_fits()
    assert g.phi == pytest.approx([FakeProjDataInfo.PHI0 + view * math.pi / 4 for view in (3, 4, 5, 6)])
    assert g.s == pytest.approx([FakeProjDataInfo.S0 + 20 * t for t in (-1, 0, 1, 2, 3)])
    assert g.k == pytest.approx([-160, -120, -80])
    # each segment is centred in the scanner, whatever its first number is
    assert g.m == {-1: (-5, 0, 5), 0: (-7.5, -2.5, 2.5, 7.5), 1: (-5, 0, 5)}
