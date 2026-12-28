# SPDX-License-Identifier: Apache-2.0
"""Reads use one of STIR's threads: a team of them is slow while other programs keep the processor busy (#437)."""

import sys
import types

import pytest

from pet_projection_data_visualization.stir_interface import one_thread as module
from pet_projection_data_visualization.stir_interface.one_thread import one_thread
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway


class FakeOpenMP:
    """The two functions of OpenMP that are used, as ``ctypes`` gives them."""

    def __init__(self, threads: int) -> None:
        self.threads = threads
        self.omp_get_max_threads = lambda: self.threads
        self.omp_set_num_threads = lambda n: setattr(self, "threads", n)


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


@pytest.mark.skipif(sys.platform == "win32", reason="STIR's OpenMP is not found there, and reads are not slow")
def test_real_stir_reads_with_one_thread():
    stir = pytest.importorskip("stir")
    scanner = stir.Scanner.get_scanner_from_name("Siemens mMR")
    info = stir.ProjDataInfo.construct_proj_data_info(scanner, 1, 1, 63, 21, False)
    data = stir.ProjDataInMemory(stir.ExamInfo(), info)
    seen: list[int] = []

    class Watched:
        """The data, noting the number of threads at each call."""

        def __getattr__(self, name: str) -> object:
            seen.append(stir.get_max_num_threads())
            return getattr(data, name)

    before = stir.get_max_num_threads()
    stir.set_num_threads(3)  # also where there is one core, or OMP_NUM_THREADS=1
    try:
        if stir.get_max_num_threads() != 3:
            pytest.skip("this STIR was built without OpenMP")
        handle = SwigStirGateway(stir_module=stir).wrap(data)
        handle._pd = Watched()
        for read in (
            lambda: handle.read_segment(0, 0),
            lambda: handle.read_sinogram(0, 1, 0),
            lambda: handle.read_viewgram(0, 1, 0),
        ):
            seen.clear()
            read()
            assert seen and set(seen) == {1}
            assert stir.get_max_num_threads() == 3
    finally:
        stir.set_num_threads(before)
