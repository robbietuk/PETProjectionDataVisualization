# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Writing files."""

from __future__ import annotations

from PySide6 import QtCore


def write_file(path: str, data: bytes) -> None:
    """Write ``data`` to ``path``. Raises ``OSError`` with the reason. A file that is there is replaced only once
    everything is written, so that a full disk does not cost it, unless its folder takes no new files."""
    out = QtCore.QSaveFile(path)
    out.setDirectWriteFallback(True)  # write into the file itself where its folder takes no new files
    Mode = QtCore.QIODevice.OpenModeFlag
    if not out.open(Mode.WriteOnly | Mode.Unbuffered):  # a buffer would lose the reason
        raise OSError(out.errorString())
    left = data
    while left:  # on a full disk Qt may write a part and report no error until the next try
        written = out.write(left)
        if written <= 0:
            raise OSError(out.errorString())  # without commit() the old file stays
        left = left[written:]
    if not out.commit():
        raise OSError(out.errorString())
