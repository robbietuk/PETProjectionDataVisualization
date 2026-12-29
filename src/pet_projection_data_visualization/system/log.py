# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""The log file."""

from __future__ import annotations

import logging
import warnings
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Final

_PACKAGE: Final = __name__.split(".")[0]  # its logger gets the messages of every layer
LOG_FILE_NAME = "viewer.log"  # what a short message on screen leaves out
_MAX_LOG_BYTES = 1_000_000


def start_log(folder: Path | None, no_folder: str) -> Path | None:
    """Write the package's log messages to a file in ``folder`` from now on, and return its path. None, with
    a warning, if the file cannot be written or there is no folder, for the reason ``no_folder``: the viewer works
    without it."""
    logger = logging.getLogger(_PACKAGE)
    for handler in logger.handlers[:]:
        if isinstance(handler, RotatingFileHandler):  # an earlier ``launch`` of this Python session
            logger.removeHandler(handler)
            handler.close()
    if folder is None:
        warnings.warn(f"cannot write a log file: {no_folder}", RuntimeWarning, stacklevel=2)
        return None
    path = folder / LOG_FILE_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=_MAX_LOG_BYTES, backupCount=1, encoding="utf-8", errors="backslashreplace"
        )
    except OSError as exc:
        warnings.warn(f"cannot write the log file {path}: {exc}", RuntimeWarning, stacklevel=2)
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return path
