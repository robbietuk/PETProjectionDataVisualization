# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The mark that a restart with STIR's library folders leaves until the viewer works.

Libraries that do not fit the viewer can end the process before it can say anything. The mark is written just
before such a restart and removed by the restarted viewer; one that is still there tells the next start that the
last one failed. It is a small file next to the saved setting.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import logging
import os
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final, cast

MARK_FILE_NAME: Final = "stir-start.json"
_STARTING_SECONDS: Final = 15.0  # a start that takes longer hangs, or its process number is in use again
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StartMark:
    python_dir: str  # where that STIR is
    library_dirs: str  # the folders that the restart added, as in RESTART_MARKER
    pid: int  # of the viewer; a restart keeps it
    tested: bool  # an earlier start failed too, and the libraries have passed the test since (see ``check_stir``)
    time: float  # when the restart was

    def failed(self) -> bool:
        """Whether that start has failed. Another viewer that is still starting has not. Only for a process that
        does not have the library folders itself."""
        starting = 0 <= time.time() - self.time < _STARTING_SECONDS and _is_running(self.pid)
        return self.pid == os.getpid() or not starting


def _is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":  # os.kill would send Ctrl-C there
        return _is_running_on_windows(pid)
    try:
        os.kill(pid, 0)  # sends nothing
    # guardlint: ignore[exceptions/no-silent-fallback] this is the answer: it is another user's process
    except PermissionError:
        return True
    # guardlint: ignore[exceptions/no-silent-fallback] this is the answer: no such process
    except (ProcessLookupError, OverflowError):
        return False
    return not _is_zombie(pid)


def _is_zombie(pid: int) -> bool:
    """Whether the process has ended and only its parent does not know yet; False where Linux's /proc is missing."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_bytes()
    # guardlint: ignore[exceptions/no-silent-fallback] macOS has no such file: the process then counts as running
    except OSError:
        return False
    return stat.rpartition(b")")[2].split()[:1] in ([b"Z"], [b"X"])  # the name before it may hold anything


if sys.platform == "win32":

    def _is_running_on_windows(pid: int) -> bool:
        synchronize, wait_timeout, access_denied = 0x00100000, 0x102, 5
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        process = kernel32.OpenProcess(synchronize, 0, ctypes.c_uint32(pid))
        if process is None:
            return ctypes.get_last_error() == access_denied  # another user's
        try:
            return kernel32.WaitForSingleObject(process, 0) == wait_timeout  # it is signalled once it has ended
        finally:
            kernel32.CloseHandle(process)


def read_mark(file: Path | None) -> StartMark | None:
    if file is None:
        return None
    try:
        data: object = json.loads(file.read_text(encoding="utf-8"))
    # guardlint: ignore[exceptions/no-silent-fallback] normally there is none; a damaged one says nothing
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    values = cast(dict[str, object], data)
    python_dir, library_dirs, pid = values.get("python_dir"), values.get("library_dirs"), values.get("pid")
    started = values.get("time")
    if (
        not isinstance(started, (int, float))
        or not isinstance(python_dir, str)
        or not isinstance(library_dirs, str)
        or not isinstance(pid, int)
    ):
        return None
    return StartMark(python_dir, library_dirs, pid, values.get("tested") is True, started)


def write_mark(file: Path | None, mark: StartMark) -> None:
    """Without a folder to write in, every start is as if the last one had worked."""
    if file is None:
        return
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(asdict(mark)) + "\n", encoding="utf-8")
    except OSError as exc:
        _log.info("cannot write %s: %s", file, exc)


def remove_mark(file: Path | None) -> None:
    if file is not None:
        with contextlib.suppress(OSError):  # e.g. a folder that became read-only
            file.unlink(missing_ok=True)
