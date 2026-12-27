# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The mark that a restart with STIR's library folders leaves until the viewer works.

Libraries that do not fit the viewer can end the process before it can say anything. The mark is written just
before such a restart and removed by the restarted viewer; one that is still there tells the next start that the
last one failed. It is a small file next to the saved setting.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Final, cast

MARK_FILE_NAME: Final = "stir-start.json"
_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StartMark:
    python_dir: str  # where that STIR is
    library_dirs: str  # the folders that the restart added, as in RESTART_MARKER
    pid: int  # of the viewer; a restart keeps it
    tested: bool  # the viewer and STIR had just passed the test with these folders (see ``check_stir``)

    def failed(self) -> bool:
        """Whether that start has failed. Another viewer that is still starting has not. Only for a process that
        does not have the library folders itself."""
        return self.pid == os.getpid() or not _is_running(self.pid)


def _is_running(pid: int) -> bool:
    if sys.platform == "win32" or pid <= 0:  # no restarts there, and os.kill would send Ctrl-C
        return False
    try:
        os.kill(pid, 0)  # sends nothing
    # guardlint: ignore[exceptions/no-silent-fallback] this is the answer: it is another user's process
    except PermissionError:
        return True
    # guardlint: ignore[exceptions/no-silent-fallback] this is the answer: no such process
    except (ProcessLookupError, OverflowError):
        return False
    return True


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
    if not isinstance(python_dir, str) or not isinstance(library_dirs, str) or not isinstance(pid, int):
        return None
    return StartMark(python_dir, library_dirs, pid, values.get("tested") is True)


def write_mark(file: Path | None, mark: StartMark) -> None:
    """Without a folder to write in, the viewer starts as if there were no marks."""
    if file is None:
        return
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(asdict(mark)) + "\n", encoding="utf-8")
    except OSError as exc:
        _log.warning("cannot write %s: %s", file, exc)


def remove_mark(file: Path | None) -> None:
    if file is not None:
        with contextlib.suppress(OSError):  # e.g. a folder that became read-only
            file.unlink(missing_ok=True)
