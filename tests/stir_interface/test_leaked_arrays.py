# SPDX-License-Identifier: Apache-2.0
"""``ArrayReader`` with stand-ins for STIR's ``as_array``; the real one is in test_real_stir_integration.py."""

import ctypes
import sys
import weakref

import numpy as np
import pytest

from fakes import FakeArray, FakeProjData, make_fake_stir
from pet_projection_data_visualization.stir_interface.leaked_arrays import ArrayReader, returns_leaked_arrays
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway

pytestmark = pytest.mark.skipif(sys.implementation.name != "cpython", reason="counts references")


def leaky(dtype=np.float32):
    """A new array with one reference too many, as STIR 6.4 and 6.5 return it."""
    out = np.arange(6, dtype=dtype).reshape(2, 3)
    ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
    return out


def test_leaked_arrays_are_freed_and_correct():
    reader, arrays = ArrayReader(), []

    def as_array():
        out = leaky()
        arrays.append(weakref.ref(out))
        return out

    for _ in range(3):
        got = reader.read(as_array)
        np.testing.assert_array_equal(got, [[0, 1, 2], [3, 4, 5]])
        del got
    assert len(arrays) == 5 and all(a() is None for a in arrays)  # two of them in the trial


def test_a_leaked_array_of_another_type_is_freed_after_conversion():
    freed = []

    def as_array():
        out = leaky(np.float64)
        freed.append(weakref.ref(out))
        return out

    got = ArrayReader().read(as_array)
    assert got.dtype == np.float32 and got[1, 2] == 5 and all(a() is None for a in freed)


def test_a_failing_trial_does_not_fail_the_read():
    def broken():
        raise RuntimeError("no sinogram")

    freed = []

    def as_array():
        out = leaky()
        freed.append(weakref.ref(out))
        return out

    got = ArrayReader().read(as_array, trial=broken)
    assert got.dtype == np.float32
    del got
    assert len(freed) == 3 and all(a() is None for a in freed)


def test_correct_arrays_are_left_alone():
    def as_array():
        return np.ones((2, 3), np.float32)

    assert not returns_leaked_arrays(as_array)
    reader, made = ArrayReader(), []
    for _ in range(3):
        got = reader.read(as_array)
        same = np.ones((2, 3), np.float32)
        made.append((sys.getrefcount(got), sys.getrefcount(same)))
        np.testing.assert_array_equal(got, same)
    assert all(a == b for a, b in made)


def test_arrays_that_someone_else_holds_are_left_alone():
    """The same array each time (a library that keeps it), or new ones that are also kept elsewhere."""
    kept = np.ones((2, 3), np.float32)
    before = sys.getrefcount(kept)
    reader = ArrayReader()
    for _ in range(5):
        reader.read(FakeArray(kept).as_array)
    after = sys.getrefcount(kept)  # counted outside the assert, which adds some itself
    assert after == before

    leaking = ArrayReader()
    leaking.read(leaky)  # the trial shows the fault ...
    leaking.read(lambda: np.ones(3, np.float32))  # ... but this array has nothing to give back
    held = [np.ones(3, np.float32)] * 3
    before = sys.getrefcount(held[0])
    leaking.read(lambda: held[0])
    after = sys.getrefcount(held[0])
    assert after == before


@pytest.mark.parametrize("leaks", [False, True])
def test_the_first_segment_is_copied_only_once(monkeypatch, leaks):
    """The trial at the first read copies a sinogram twice, not the whole segment, which can be very large."""
    pd, copies = FakeProjData(), []

    class Counting(FakeArray):
        def as_array(self):
            copies.append(self._a.ndim)
            out = self._a.copy()
            if leaks:
                ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
            return out

        def get_sinogram(self, axial):
            return Counting(self._a[:, axial, :])

    monkeypatch.setattr(pd, "get_segment_by_view", lambda segment, tof=0: Counting(pd.data[(segment, tof)]))
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    np.testing.assert_array_equal(handle.read_segment(0, 0), pd.data[(0, 0)])
    assert copies.count(3) == 1


def test_the_gateway_frees_segments_and_sinograms(monkeypatch):
    pd, freed = FakeProjData(), []

    class Leaky(FakeArray):
        def as_array(self):
            out = self._a.copy()
            ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
            freed.append(weakref.ref(out))
            return out

        def get_sinogram(self, axial):
            return Leaky(self._a[:, axial, :])

    def segment_by_view(segment, tof=0):
        return Leaky(pd.data[(segment, tof)])

    def sinogram(axial, segment, odd=False, tof=0):
        return Leaky(pd.data[(segment, tof)][:, axial, :])

    monkeypatch.setattr(pd, "get_segment_by_view", segment_by_view)
    monkeypatch.setattr(pd, "get_sinogram", sinogram)
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    for _ in range(2):
        np.testing.assert_array_equal(handle.read_segment(1, -1), pd.data[(1, -1)])
        np.testing.assert_array_equal(handle.read_sinogram(1, 2, -1), pd.data[(1, -1)][:, 2, :])
    assert freed and all(a() is None for a in freed)
