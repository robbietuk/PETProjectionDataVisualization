# SPDX-License-Identifier: Apache-2.0
"""Reads use one of STIR's threads: a team of them is slow while other programs keep the processor busy (#437)."""

import sys
import types

import pytest

from pet_projection_data_visualization.stir_interface import one_thread as module
from pet_projection_data_visualization.stir_interface.one_thread import one_thread


class FakeOpenMP:
    """The two functions of OpenMP that are used, as ``ctypes`` gives them."""

    def __init__(self, threads: int) -> None:
        self.threads = threads

        def get() -> int:
            return self.threads

        def put(number: int) -> None:
            self.threads = number

        self.omp_get_max_threads, self.omp_set_num_threads = get, put  # functions: they take ``argtypes``


@pytest.fixture
def load(monkeypatch):
    """Gives STIR's library this content: an ``OpenMP``, or nothing."""

    def use(library: object, name: str = "stir._stir") -> None:
        for key in ("stir._stir", "_stir"):
            monkeypatch.delitem(sys.modules, key, raising=False)
        extension = types.ModuleType(name)
        extension.__file__ = "/stir/_stir.so"
        monkeypatch.setitem(sys.modules, name, extension)
        monkeypatch.setattr(module.ctypes, "CDLL", lambda _path: library)
        module._thread_count.cache_clear()

    yield use
    module._thread_count.cache_clear()


@pytest.mark.parametrize("name", ["stir._stir", "_stir"])
def test_one_thread_inside_and_the_old_number_afterwards(load, name):
    openmp = FakeOpenMP(6)
    load(openmp, name)
    with one_thread():
        assert openmp.threads == 1
    assert openmp.threads == 6


def test_a_failed_read_gives_the_threads_back(load):
    openmp = FakeOpenMP(6)
    load(openmp)
    with pytest.raises(RuntimeError, match="cannot be read"), one_thread():
        raise RuntimeError("cannot be read")
    assert openmp.threads == 6


def test_a_stir_without_openmp_reads_as_before(load):
    load(object())
    with one_thread():
        pass


def test_a_library_that_cannot_be_asked_leaves_the_read_alone(load, monkeypatch):
    def refuse(_path: str) -> object:
        raise OSError("cannot open")

    load(object())
    monkeypatch.setattr(module.ctypes, "CDLL", refuse)
    with one_thread():
        pass
