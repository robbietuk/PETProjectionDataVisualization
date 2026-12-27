# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Free the arrays that STIR's ``as_array()`` returns.

``as_array()`` in STIR's Python bindings returns a new numpy array with one reference too many, so Python
never frees it and every segment or sinogram read stays in memory. Measured with conda-forge STIR 6.4.0 and
6.5.0 on Linux. ``ArrayReader`` gives that reference back.

Giving back a reference that is not spare would crash Python, so it is done only when all of these hold:

* the ``as_array`` is one of STIR's own methods. Another object's method may keep the array it returns, which
  looks the same as the fault;
* a trial at the first read shows the fault: two calls return two different arrays, each with exactly one
  reference more than a new numpy array has when it is made in the same way;
* the array at hand has that one extra reference too.

With a STIR that does not have the fault, nothing is done.

``as_array()`` has a second fault: when there is no memory for the array, it writes through a null pointer,
which ends Python. ``ArrayReader`` therefore first checks that there is (see ``check_memory``).
"""

from __future__ import annotations

import ctypes
import sys
import types
from collections.abc import Callable

import numpy as np
import numpy.typing as npt


def _counted(make: Callable[[], object]) -> tuple[object, int]:
    """What ``make`` returns and its reference count at that moment. Counts are only comparable with each
    other: what the call itself adds depends on the Python version."""
    out = make()
    return out, sys.getrefcount(out)


def _normal_count() -> int:
    return _counted(lambda: np.empty(1, dtype=np.float32))[1]


def _is_stirs_own(as_array: Callable[[], object]) -> bool:
    """Whether ``as_array`` is a method that STIR's Python module defines, not one that only looks like it, such
    as that of a Python class built on one of STIR's."""
    if isinstance(as_array, types.MethodType):  # written in Python
        module = as_array.__module__
    elif isinstance(as_array, types.BuiltinMethodType):  # compiled: only the class that has it names a module
        classes = type(as_array.__self__).__mro__
        module = next((cls.__module__ for cls in classes if as_array.__name__ in cls.__dict__), None)
    else:
        return False
    return str(module).partition(".")[0] in ("stir", "_stir")


def check_memory(shape: tuple[int, ...]) -> None:
    """Raise ``MemoryError`` if there is no memory for a float32 array of this shape now. It is made and let go
    of at once, never filled, so this costs next to nothing. Other threads can still take the memory before STIR
    does, and a system that promises more memory than it has may not refuse."""
    np.empty(shape, dtype=np.float32)


def _give_back(obj: object) -> None:
    ctypes.pythonapi.Py_DecRef(ctypes.py_object(obj))


def returns_leaked_arrays(make: Callable[[], object]) -> bool:
    """Whether the arrays ``make`` returns have one reference too many (see the module's docstring)."""
    if sys.implementation.name != "cpython":
        return False
    (a, count_a), (b, count_b) = _counted(make), _counted(make)
    leaked = (
        isinstance(a, np.ndarray)
        and isinstance(b, np.ndarray)
        and a is not b
        and count_a == count_b == _normal_count() + 1
    )
    if leaked:
        _give_back(a)
        _give_back(b)
    return leaked


class ArrayReader:
    """Calls ``as_array`` functions, and frees what they return once the caller lets go of it."""

    def __init__(self) -> None:
        self._leaks: bool | None = None  # not tried yet

    def read(
        self,
        as_array: Callable[[], object],
        trial: Callable[[], Callable[[], object]] | None = None,
        shape: tuple[int, ...] = (),
    ) -> npt.NDArray[np.float32]:
        """The result of ``as_array()`` as float32. ``trial`` gets a cheaper ``as_array`` of the same library
        for the trial at the first read (default: ``as_array`` itself). ``shape`` is what ``as_array`` is
        expected to return: ``MemoryError`` if there is no memory for it."""
        check_memory(shape)
        if not _is_stirs_own(as_array):
            return np.asarray(as_array(), dtype=np.float32)
        if self._leaks is None:
            self._leaks = self._try_out(as_array, trial, shape)
            check_memory(shape)  # again: the trial can leave less
        out, count = _counted(as_array)
        if self._leaks and isinstance(out, np.ndarray) and count == _normal_count() + 1:
            _give_back(out)
        return np.asarray(out, dtype=np.float32)

    @staticmethod
    def _try_out(
        as_array: Callable[[], object], trial: Callable[[], Callable[[], object]] | None, shape: tuple[int, ...]
    ) -> bool:
        if trial is not None:
            try:
                cheaper = trial()
                if _is_stirs_own(cheaper):
                    return returns_leaked_arrays(cheaper)
            except Exception:  # noqa: BLE001 - only a cheaper stand-in: its failure must not fail the read
                pass
        check_memory((2, *shape))  # the trial has two arrays at the same time
        return returns_leaked_arrays(as_array)
