# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: a picture as the bytes of a file."""

from __future__ import annotations

from PySide6 import QtCore, QtGui


def encoded(picture: QtGui.QImage, file_format: str) -> bytes:
    """What a file of ``picture`` in this format holds."""
    buffer = QtCore.QBuffer()
    buffer.open(QtCore.QIODevice.OpenModeFlag.ReadWrite)
    writer = QtGui.QImageWriter(buffer, QtCore.QByteArray(file_format.encode()))
    if not writer.write(picture):
        raise ValueError(writer.errorString())
    return bytes(buffer.data().data())
