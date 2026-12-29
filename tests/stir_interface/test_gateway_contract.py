# SPDX-License-Identifier: Apache-2.0
"""One contract, run against every ``StirProjDataHandle`` implementation we can build here.

The real-STIR variant lives in test_real_stir_integration.py and reuses ``check_handle_contract``.
"""

import numpy as np
import pytest

from fakes import (
    FakeHandle,
    FakeProjData,
    FakeProjDataIndicesOnly,
    FakeScanner,
    ShiftedProjData,
    make_fake_stir,
    shifted_source,
    small_demo,
)
from helpers import need
from pet_projection_data_visualization.model import GeometryNote, ScannerGeometry
from pet_projection_data_visualization.stir_interface import ProjDataLayout, StirProjDataHandle
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway


def check_handle_contract(h: StirProjDataHandle, nans: int = 0) -> None:
    """``nans``: how many of them every segment and TOF bin holds."""
    assert isinstance(h, StirProjDataHandle)
    assert isinstance(h.name, str) and h.name
    lay = h.layout()
    assert isinstance(lay, ProjDataLayout)
    assert lay.min_segment <= lay.max_segment and lay.min_view <= lay.max_view
    assert lay.min_tangential <= lay.max_tangential and lay.min_tof <= lay.max_tof
    assert set(lay.axial_ranges) == set(range(lay.min_segment, lay.max_segment + 1))
    assert all(lo <= hi for lo, hi in lay.axial_ranges.values())
    assert isinstance(lay.scanner, str) and isinstance(lay.timing_resolution, float | None)
    assert isinstance(lay.tof_mash_factor, int)
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in h.metadata().items())

    geometry = h.geometry()  # the geometry, for every bin, or a note saying why there is none
    if isinstance(geometry, ScannerGeometry):
        for seg, (lo, hi) in lay.axial_ranges.items():
            for view, axial, tangential in (
                (lay.min_view, lo, lay.min_tangential),
                (lay.max_view, hi, lay.max_tangential),
            ):
                assert need(geometry.lor_ends(seg, view, axial, tangential)).shape == (2, 3)
        assert (geometry.k is not None) == (lay.max_tof > lay.min_tof)
    else:
        assert isinstance(geometry, GeometryNote)

    n_view = lay.max_view - lay.min_view + 1
    n_tang = lay.max_tangential - lay.min_tangential + 1
    for seg, (lo, hi) in lay.axial_ranges.items():
        for tof in (lay.min_tof, lay.max_tof):
            a = h.read_segment(seg, tof)
            assert a.dtype == np.float32
            assert a.shape == (n_view, hi - lo + 1, n_tang)
            assert np.isnan(a).sum() == nans and not np.isinf(a).any()
            np.testing.assert_array_equal(a, h.read_segment(seg, tof))  # repeatable
    with pytest.raises(Exception):  # noqa: B017, PT011 - any failure is fine
        h.read_segment(lay.max_segment + 5, lay.min_tof)

    # one sinogram must equal the corresponding slice of the segment
    for seg, (lo, hi) in lay.axial_ranges.items():
        for tof in (lay.min_tof, lay.max_tof):
            for ax in (lo, hi):
                sino = np.asarray(h.read_sinogram(seg, ax, tof))
                assert sino.dtype == np.float32 and sino.shape == (n_view, n_tang)
                np.testing.assert_array_equal(sino, h.read_segment(seg, tof)[:, ax - lo, :])
            for view in (lay.min_view, lay.max_view):  # and so must one viewgram
                viewgram = np.asarray(h.read_viewgram(seg, view, tof))
                assert viewgram.dtype == np.float32 and viewgram.shape == (hi - lo + 1, n_tang)
                np.testing.assert_array_equal(viewgram, h.read_segment(seg, tof)[view - lay.min_view])


def _fake_handle():
    return FakeHandle(small_demo(), meta={"scanner": "demo"})


def _swig_over_fake_stir():
    pd = FakeProjData()
    return SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)


def _swig_over_fake_stir_with_geometry():
    pd = FakeProjData(scanner=FakeScanner())
    return SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)


def _swig_over_fake_stir_indices_only():
    pd = FakeProjDataIndicesOnly()
    return SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)


def _shifted_fake_handle():
    return FakeHandle(shifted_source())


def _swig_over_shifted_fake_stir():
    pd = ShiftedProjData(scanner=FakeScanner())
    return SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)


@pytest.mark.parametrize(
    ("make", "nans"),
    [
        (_fake_handle, 0),
        (_shifted_fake_handle, 0),
        (_swig_over_fake_stir, 1),
        (_swig_over_shifted_fake_stir, 0),
        (_swig_over_fake_stir_with_geometry, 1),
        (_swig_over_fake_stir_indices_only, 1),
    ],
    ids=[
        "fake-handle",
        "fake-handle-not-from-0",
        "swig-gateway-fake-stir",
        "swig-gateway-not-from-0",
        "swig-gateway-with-geometry",
        "swig-gateway-segment-indices-only",
    ],
)
def test_handle_contract(make, nans):
    check_handle_contract(make(), nans)
