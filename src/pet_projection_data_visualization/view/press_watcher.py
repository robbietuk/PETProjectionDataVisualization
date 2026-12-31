# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: notices the mouse and the focus while key presses wait to be drawn."""

from __future__ import annotations

from PySide6 import QtCore

from ._compat import override


class PressWatcher(QtCore.QObject):
    """An application-wide event filter, on while steps wait (``ViewerWindow._wait_with``). ``pressed`` comes before
    the click or the turn of the wheel does anything, so that it acts on the slice the keys before it lead to. It
    also comes when the focus moves: the next key may change another row, which must first show its value."""

    pressed = QtCore.Signal()

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        Type = QtCore.QEvent.Type
        if event.type() in (
            Type.MouseButtonPress,
            Type.MouseButtonRelease,
            Type.MouseButtonDblClick,
            Type.Wheel,
            Type.FocusIn,
        ):
            self.pressed.emit()
        return False
