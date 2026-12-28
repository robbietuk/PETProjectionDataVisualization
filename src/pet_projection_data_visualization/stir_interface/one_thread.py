# SPDX-License-Identifier: Apache-2.0
"""Reads with one OpenMP thread, for STIR on a busy computer (#437).

STIR 6.2 to 6.5 starts a team of threads, one per core, for every view that it reads, only to add up the sizes of an
array. With GNU's OpenMP (Linux) the threads spin while they wait for each other. If other programs use the cores, one
segment then takes seconds, and the window is frozen meanwhile. STIR 6.6 does not do this: this file can go when that is
the oldest supported version.

``stir.set_num_threads(1)`` would do the same, but prints a warning each time. ``OMP_WAIT_POLICY`` and
``GOMP_SPINCOUNT`` still left reads of up to a second, and are only read while STIR is loaded."""

from __future__ import annotations

import contextlib
import ctypes
import functools
import logging
import sys
from collections.abc import Callable, Generator

_log = logging.getLogger(__name__)


@functools.cache
def _thread_count(extension: str) -> tuple[Callable[[], int], Callable[[int], None]] | None:
    """OpenMP's ``omp_get_max_threads`` and ``omp_set_num_threads`` for ``extension``, STIR's loaded library. Asking
    that library finds the OpenMP that it was linked to, and not another one in this process. None if STIR was built without
    OpenMP, and on Windows, where this does not find it and where reads are not slow."""
    try:
        library = ctypes.CDLL(extension)
        get, put = library.omp_get_max_threads, library.omp_set_num_threads
    except (OSError, AttributeError) as exc:
        _log.debug("STIR's number of threads stays as it is: %s", exc)
        return None
    get.argtypes, get.restype = (), ctypes.c_int
    put.argtypes, put.restype = (ctypes.c_int,), None
    return get, put


@contextlib.contextmanager
def one_thread() -> Generator[None]:
    """STIR uses one thread inside this. The number belongs to the calling thread: STIR code that runs in other
    threads keeps its own, and the caller has the old number back afterwards."""
    module = sys.modules.get("stir._stir") or sys.modules.get("_stir")  # the second in a build without a package
    file = None if module is None else module.__file__
    count = None if file is None else _thread_count(file)
    if count is None:
        yield
        return
    get, put = count
    before = get()
    try:
        put(1)
        yield
    finally:
        put(before)
