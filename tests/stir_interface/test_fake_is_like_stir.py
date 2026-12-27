# SPDX-License-Identifier: Apache-2.0
"""The stand-in for STIR must not be easier to use than STIR 6.5, or faults show only where STIR is installed.

test_real_stir_integration.py runs ``check_reads_like_stir`` on STIR itself."""

import sys

import numpy as np
import pytest

from fakes import FakeGeProjData, FakeProjData, FakeStreamProjData, ShiftedProjData


def check_reads_like_stir(pd) -> None:
    """``pd`` is a ``stir.ProjData`` (STIR 6.4 or newer) or a stand-in for one. Segments that do not exist are not asked for here: for a
    file, STIR may then allocate many GB before it raises ``RuntimeError``."""
    segment, tof = pd.get_min_segment_num(), pd.get_max_tof_pos_num()
    axial, view = pd.get_max_axial_pos_num(segment), pd.get_max_view_num()

    for read in (
        lambda: pd.get_segment_by_view(segment, tof),
        lambda: pd.get_segment_by_view(segment, tof).get_sinogram(axial),
        lambda: pd.get_sinogram(axial, segment, False, tof),
        lambda: pd.get_viewgram(view, segment, False, tof),
    ):  # a new array each time, so writing to one changes neither the next one nor the data
        part = read()
        first = part.as_array()
        before = first.copy()
        first += 1
        np.testing.assert_array_equal(part.as_array(), before)
        np.testing.assert_array_equal(read().as_array(), before)

    even = (pd.get_max_tangential_pos_num() - pd.get_min_tangential_pos_num()) % 2 == 1
    for read, number in ((pd.get_sinogram, axial), (pd.get_viewgram, view)):
        plain, odd = read(number, segment, False, tof).as_array(), read(number, segment, True, tof).as_array()
        assert odd.shape == (plain.shape[0], plain.shape[1] + even)  # one more column, unless they are odd already
        np.testing.assert_array_equal(odd[:, : plain.shape[1]], plain)
        assert not odd[:, plain.shape[1] :].any()

    for missing in (
        lambda: pd.get_sinogram(axial + 1, segment, False, tof),
        lambda: pd.get_sinogram(pd.get_min_axial_pos_num(segment) - 1, segment, False, tof),
        lambda: pd.get_sinogram(axial, segment, False, tof + 1),
        lambda: pd.get_viewgram(view + 1, segment, False, tof),
        lambda: pd.get_viewgram(pd.get_min_view_num() - 1, segment, False, tof),
    ):
        with pytest.raises(RuntimeError, match="out-of-range"):
            missing()


@pytest.mark.parametrize("make", [FakeProjData, ShiftedProjData, lambda: FakeStreamProjData(set())])
def test_the_stand_in_reads_like_stir(make):
    check_reads_like_stir(make())


def test_the_check_covers_both_an_even_and_an_odd_number_of_tangential_positions():
    """STIR's odd flag does nothing to an odd number, so one stand-in must have an even number."""
    both = FakeProjData(), ShiftedProjData()
    counts = [pd.get_max_tangential_pos_num() - pd.get_min_tangential_pos_num() + 1 for pd in both]
    assert [count % 2 for count in counts] == [0, 1]


@pytest.mark.parametrize(("segment", "tof"), [(2, 0), (-2, 0), (0, 2), (0, -2)])
def test_a_segment_that_does_not_exist_is_a_runtime_error(segment: int, tof: int):
    for pd in (FakeProjData(), FakeGeProjData(tof=True)):
        with pytest.raises(RuntimeError, match="error reading data"):
            pd.get_segment_by_view(segment, tof)


def test_a_sinogram_that_a_segment_does_not_have_fails_the_test():
    """STIR does not check the number: it can end the whole process (seen with 6.5, one beyond the last)."""
    segment = FakeProjData().get_segment_by_view(1, 0)
    for axial in (-1, 3):
        with pytest.raises(pytest.fail.Exception, match="can end the whole process"):
            segment.get_sinogram(axial)


@pytest.mark.skipif(sys.implementation.name != "cpython", reason="counts references")
def test_every_array_has_one_reference_too_many():
    """STIR 6.3 to 6.5 never free what ``as_array`` returns. Not checked with STIR itself, which may be newer."""
    pd = FakeProjData()
    parts = (pd.get_segment_by_view(0, 0), pd.get_sinogram(0, 0), pd.get_viewgram(0, 0))
    for part in (*parts, parts[0].get_sinogram(0)):
        array, normal = part.as_array(), np.empty(1)
        extra = sys.getrefcount(array) - sys.getrefcount(normal)
        assert extra == 1
        assert type(part).as_array.__module__ == "stir"  # so that the viewer frees it, see ``leaked_arrays``


def test_every_part_holds_a_nan():
    pd = FakeProjData()
    for (segment, tof), data in pd.data.items():
        assert np.isnan(data[:, 0]).any() and np.isnan(pd.get_segment_by_view(segment, tof).as_array()).any()
