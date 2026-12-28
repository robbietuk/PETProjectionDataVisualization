# SPDX-License-Identifier: Apache-2.0
"""How the view models write the errors they report to the log."""

from __future__ import annotations

import logging


def log_error(logger: logging.Logger, message: str, exc: Exception | None = None) -> None:
    """Log ``message``, which names the reason ``exc``. With the traceback, unless the reason is one that is expected
    of files and of a missing STIR: the text of any other, such as ``'x'`` of a ``KeyError``, may say nothing."""
    logger.error("%s", message, exc_info=None if isinstance(exc, (OSError, ImportError)) else exc)
