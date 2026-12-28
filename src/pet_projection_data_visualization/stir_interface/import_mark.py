# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The mark that is there while ``import stir`` runs in the viewer.

A library of STIR can end the process during the import, and no ``except`` catches that. A mark that is still
there tells the next import of that STIR that the last one did not return, so STIR is tested in a child process
first. Each STIR has a mark of its own: when one is refused, another is tried, and that must not clear the first.
"""

from __future__ import annotations

import os
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from .._library_path import library_path_var
from .start_mark import StartMark, read_mark, remove_mark, write_mark
from .stir_config import StirLocation, import_mark_path, is_frozen, why_import_fails


@contextmanager
def import_marked(
    location: StirLocation, use_dll_dirs: bool, config_file: Path | None = None
) -> Generator[None, None, None]:
    """Run ``import stir`` from ``location`` inside this. Raises ``ImportError`` instead if the last import of that
    STIR ended the process and it still doesn't load in a child process, or loaded there and ended this one again.

    Not in the packaged app, which has its own STIR and no Python for the test."""
    file = None if is_frozen() else import_mark_path(location.python_dir, config_file)
    if file is None:
        yield
        return
    mark = read_mark(file)
    libraries = os.environ.get(library_path_var(), "")
    failed = mark is not None and mark.failed()
    if mark is not None and failed:
        problem = why_import_fails(location, use_dll_dirs)
        if problem is not None:
            raise ImportError(f"loading it closed the viewer last time, and a test now failed too: {problem}")
        # once is forgiven: it may have been Ctrl-C, or STIR has been repaired
        if mark.tested and mark.library_dirs == libraries:
            raise ImportError(
                "loading it closed the viewer the last two times, although STIR loads in a test. To try again, save "
                f"the folder in the STIR setup window, or delete {file}"
            )
    write_mark(file, StartMark(location.python_dir, libraries, os.getpid(), failed, time.time()))
    try:
        yield
    finally:
        mark = read_mark(file)
        if mark is not None and mark.pid == os.getpid():  # not that of another viewer that is just importing
            remove_mark(file)
