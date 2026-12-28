# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""What ``import stir`` runs in: STIR's own folder, and not the user's current one. The current folder often holds data
from somebody else, and only STIR's own files may decide what STIR loads. How the process handles signals stays as it
was: that is for the program to choose, not for a library of STIR."""

from __future__ import annotations

import ctypes
import logging
import os
import signal
import sys
from collections.abc import Generator
from contextlib import contextmanager

_log = logging.getLogger(__name__)
_SIGACTION_BYTES = 1024  # more than C's struct sigaction has on any system (152 on 64-bit Linux, 16 on macOS)


@contextmanager
def in_stirs_folder(folder: str) -> Generator[None, None, None]:
    """Make ``folder`` the current one inside this. Raises ``OSError`` if that does not work: the code inside must not
    run elsewhere. The current folder is that of the whole process, so no other thread may use relative paths."""
    before: str | None = None
    try:
        before = os.getcwd()  # noqa: PTH109 - Path.cwd() changes the text of a Windows network share
    except FileNotFoundError:  # it was deleted, so there is nothing to come back to
        _log.info("the current folder does not exist any more")
    os.chdir(folder)
    try:
        with _signal_handlers_kept():
            yield
    finally:
        if before is not None:
            try:
                os.chdir(before)
            except OSError as exc:  # deleted meanwhile, for example. The import itself has worked
                _log.warning("cannot go back to the folder %s: %s", before, exc)


@contextmanager
def _signal_handlers_kept() -> Generator[None, None, None]:
    """Put the signal handlers back that a library replaces inside this. Not with Python's ``signal``, which works only
    in the main thread and does not know the handlers of libraries, such as those of ``faulthandler``."""
    if sys.platform == "win32":  # no sigaction there
        yield
        return
    sigaction = ctypes.CDLL(None, use_errno=True).sigaction
    sigaction.argtypes, sigaction.restype = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p], ctypes.c_int
    before: dict[int, ctypes.Array[ctypes.c_uint64]] = {}
    for number in signal.valid_signals():
        action = (ctypes.c_uint64 * (_SIGACTION_BYTES // 8))()
        if sigaction(number, None, action) == 0:
            before[number] = action
    try:
        yield
    finally:
        for number, action in before.items():
            if number not in (signal.SIGKILL, signal.SIGSTOP) and sigaction(number, action, None) != 0:
                _log.warning("cannot put the handler of signal %d back: %s", number, os.strerror(ctypes.get_errno()))
