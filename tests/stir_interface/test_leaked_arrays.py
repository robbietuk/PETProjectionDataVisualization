# SPDX-License-Identifier: Apache-2.0
"""``ArrayReader`` with stand-ins for STIR's ``as_array``; the real one is in test_real_stir_integration.py."""

import ctypes
import sys
import weakref

import numpy as np
import pytest

from fakes import FakeArray, FakeProjData, make_fake_stir
from pet_projection_data_visualization.stir_interface import leaked_arrays, swig_gateway
from pet_projection_data_visualization.stir_interface.leaked_arrays import ArrayReader, returns_leaked_arrays
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway

pytestmark = pytest.mark.skipif(sys.implementation.name != "cpython", reason="counts references")


def leaky(dtype=np.float32):
    """A new array with one reference too many, as STIR 6.4 and 6.5 return it."""
    out = np.arange(6, dtype=dtype).reshape(2, 3)
    ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
    return out


def stirs(function):
    """``function`` as the ``as_array`` of an object whose class is STIR's own."""

    def as_array(self):
        return function()

    as_array.__module__ = "stir"
    return type("FloatArray3D", (), {"__module__": "stir", "as_array": as_array})().as_array


@pytest.fixture
def given_back(monkeypatch) -> list[object]:
    """What the reader gives a reference of back. It is only recorded: doing it wrongly would crash the tests."""
    recorded: list[object] = []
    monkeypatch.setattr(leaked_arrays, "_give_back", recorded.append)
    return recorded


class KeepsItsLastArray:
    """Looks like the leak: each call returns another array, with one reference more than a new one has."""

    def as_array(self):
        self.last = np.ones((2, 3), np.float32)
        return self.last


def test_leaked_arrays_are_freed_and_correct():
    reader, arrays = ArrayReader(), []

    def as_array():
        out = leaky()
        arrays.append(weakref.ref(out))
        return out

    for _ in range(3):
        got = reader.read(stirs(as_array))
        np.testing.assert_array_equal(got, [[0, 1, 2], [3, 4, 5]])
        del got
    assert len(arrays) == 5 and all(a() is None for a in arrays)  # two of them in the trial


def test_a_leaked_array_of_another_type_is_freed_after_conversion():
    freed = []

    def as_array():
        out = leaky(np.float64)
        freed.append(weakref.ref(out))
        return out

    got = ArrayReader().read(stirs(as_array))
    assert got.dtype == np.float32 and got[1, 2] == 5 and all(a() is None for a in freed)


def test_a_failing_trial_does_not_fail_the_read():
    def broken():
        raise RuntimeError("no sinogram")

    freed = []

    def as_array():
        out = leaky()
        freed.append(weakref.ref(out))
        return out

    got = ArrayReader().read(stirs(as_array), trial=broken)
    assert got.dtype == np.float32
    del got
    assert len(freed) == 3 and all(a() is None for a in freed)


def test_correct_arrays_are_left_alone():
    def as_array():
        return np.ones((2, 3), np.float32)

    assert not returns_leaked_arrays(as_array)
    reader, made = ArrayReader(), []
    for _ in range(3):
        got = reader.read(stirs(as_array))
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
        reader.read(stirs(lambda: kept))
    after = sys.getrefcount(kept)  # counted outside the assert, which adds some itself
    assert after == before

    leaking = ArrayReader()
    leaking.read(stirs(leaky))  # the trial shows the fault ...
    leaking.read(stirs(lambda: np.ones(3, np.float32)))  # ... but this array has nothing to give back
    held = [np.ones(3, np.float32)] * 3
    before = sys.getrefcount(held[0])
    leaking.read(stirs(lambda: held[0]))
    after = sys.getrefcount(held[0])
    assert after == before


def test_an_object_that_keeps_its_last_array_is_left_alone(given_back):
    keeper, reader = KeepsItsLastArray(), ArrayReader()
    for _ in range(3):
        np.testing.assert_array_equal(reader.read(keeper.as_array), np.ones((2, 3)))
    assert not given_back


def test_only_arrays_from_stirs_own_as_array_are_given_back(given_back):
    """Also once STIR's own arrays have shown the fault, and for a class built on one of STIR's."""
    reader = ArrayReader()
    reader.read(stirs(np.empty(1).copy))  # no fault here, so nothing is given back ...
    assert not given_back
    reader = ArrayReader()
    reader.read(stirs(leaky))  # ... and here there is: two arrays of the trial and the one that was read
    assert len(given_back) == 3

    class Derived(type(stirs(leaky).__self__)):
        as_array = KeepsItsLastArray.as_array

    reader.read(Derived().as_array)
    reader.read(KeepsItsLastArray().as_array)
    keeper = KeepsItsLastArray()
    reader.read(lambda: keeper.as_array())
    assert len(given_back) == 3


def test_a_read_that_is_not_stirs_does_not_decide_for_stirs_own(given_back):
    reader = ArrayReader()
    reader.read(KeepsItsLastArray().as_array)
    reader.read(stirs(leaky))
    assert len(given_back) == 3


def test_a_trial_that_is_not_stirs_is_not_used(given_back):
    ArrayReader().read(stirs(lambda: np.ones(3, np.float32)), trial=lambda: KeepsItsLastArray().as_array)
    assert not given_back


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

        as_array.__module__ = "stir"

        def get_sinogram(self, axial):
            return Counting(self._a[:, axial, :])

    monkeypatch.setattr(pd, "get_segment_by_view", lambda segment, tof=0: Counting(pd.data[(segment, tof)]))
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    np.testing.assert_array_equal(handle.read_segment(0, 0), pd.data[(0, 0)])
    assert copies.count(3) == 1


def test_the_gateway_frees_what_it_reads(monkeypatch):
    pd, freed = FakeProjData(), []

    class Leaky(FakeArray):
        def as_array(self):
            out = self._a.copy()
            ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
            freed.append(weakref.ref(out))
            return out

        as_array.__module__ = "stir"

        def get_sinogram(self, axial):
            return Leaky(self._a[:, axial, :])

    def segment_by_view(segment, tof=0):
        return Leaky(pd.data[(segment, tof)])

    def sinogram(axial, segment, odd=False, tof=0):
        return Leaky(pd.data[(segment, tof)][:, axial, :])

    monkeypatch.setattr(pd, "get_segment_by_view", segment_by_view)
    monkeypatch.setattr(pd, "get_sinogram", sinogram)
    monkeypatch.setattr(pd, "get_viewgram", lambda view, segment, odd, tof: Leaky(pd.data[(segment, tof)][view]))
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    for _ in range(2):
        np.testing.assert_array_equal(handle.read_segment(1, -1), pd.data[(1, -1)])
        np.testing.assert_array_equal(handle.read_sinogram(1, 2, -1), pd.data[(1, -1)][:, 2, :])
        np.testing.assert_array_equal(handle.read_viewgram(1, 3, -1), pd.data[(1, -1)][3])
    assert freed and all(a() is None for a in freed)


# 4 PB, more than a computer has, so making such an array fails for real, on every system
TOO_LARGE = (10**5, 10**5, 10**5)


def test_too_little_memory_is_an_error_before_stir_is_asked():
    """STIR writes through a null pointer when it cannot make the array, which ends Python."""

    def crashes():
        raise AssertionError("STIR was asked for an array that does not fit")

    with pytest.raises(MemoryError):
        ArrayReader().read(stirs(crashes), shape=TOO_LARGE)
    with pytest.raises(MemoryError):
        ArrayReader().read(stirs(crashes), trial=lambda: stirs(crashes), shape=TOO_LARGE)
    with pytest.raises(MemoryError):
        ArrayReader().read(crashes, shape=TOO_LARGE)  # may still be STIR's, called by another method


def test_a_trial_with_the_array_itself_needs_memory_for_two(monkeypatch):
    """The two arrays of the trial exist at the same time."""
    asked = []

    def check_memory(shape):
        asked.append(shape)
        if shape == (2, 2, 3):
            raise MemoryError

    monkeypatch.setattr(leaked_arrays, "check_memory", check_memory)
    calls = []
    with pytest.raises(MemoryError):
        ArrayReader().read(stirs(lambda: calls.append(1)), shape=(2, 3))
    assert asked == [(2, 3), (2, 2, 3)] and not calls


def test_the_gateway_checks_the_memory_for_what_it_reads(monkeypatch):
    pd = FakeProjData()

    class Crashes:
        def as_array(self):
            raise AssertionError("STIR was asked for an array that does not fit")

        def get_sinogram(self, axial):
            return self

    monkeypatch.setattr(pd, "get_max_view_num", lambda: 10**15)
    monkeypatch.setattr(pd, "get_segment_by_view", lambda segment, tof=0: Crashes())
    monkeypatch.setattr(pd, "get_sinogram", lambda *args: Crashes())
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    with pytest.raises(MemoryError):
        handle.read_segment(0, 0)
    with pytest.raises(MemoryError):
        handle.read_sinogram(0, 0, 0)


def test_the_gateway_checks_the_memory_for_a_viewgram(monkeypatch):
    pd = FakeProjData()

    class Crashes:
        def as_array(self):
            raise AssertionError("STIR was asked for an array that does not fit")

    monkeypatch.setattr(pd, "get_max_tangential_pos_num", lambda: 10**15)
    monkeypatch.setattr(pd, "get_viewgram", lambda *args: Crashes())
    with pytest.raises(MemoryError):
        SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd).read_viewgram(0, 0, 0)


def test_every_array_stir_makes_for_the_first_segment_is_checked_for_just_before(monkeypatch):
    pd, log = FakeProjData(), []

    class Logging(FakeArray):
        def as_array(self):
            log.append(("made", self._a.shape))
            return self._a.copy()

        as_array.__module__ = "stir"

        def get_sinogram(self, axial):
            return Logging(self._a[:, axial, :])

    for module in (leaked_arrays, swig_gateway):
        monkeypatch.setattr(module, "check_memory", lambda shape: log.append(("checked", shape)))
    monkeypatch.setattr(pd, "get_segment_by_view", lambda segment, tof=0: Logging(pd.data[(segment, tof)]))
    SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd).read_segment(1, 0)
    segment, sinogram = (4, 3, 6), (4, 6)
    assert log == [
        ("checked", segment),
        ("checked", (2, *sinogram)),  # the trial has two at the same time
        ("made", sinogram),
        ("made", sinogram),
        ("checked", segment),
        ("made", segment),
        ("checked", sinogram),  # the check of the axis order
        ("made", sinogram),
    ]
