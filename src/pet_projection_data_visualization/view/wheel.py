# SPDX-License-Identifier: Apache-2.0
"""What the mouse wheel does over a control in something that scrolls."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ._compat import override


class _WheelNeedsFocus(QtCore.QObject):
    """An event filter: without the focus, a control leaves the wheel to the widget that scrolls around it."""

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if (
            event.type() == QtCore.QEvent.Type.Wheel
            and isinstance(watched, QtWidgets.QWidget)
            and not watched.hasFocus()
        ):
            event.ignore()  # Qt then offers it to the parent
            return True
        return False


def wheel_needs_focus(control: QtWidgets.QWidget) -> None:
    """For a number box or a list in something that scrolls: turning the wheel to scroll must not change it."""
    control.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)  # with WheelFocus the wheel itself gives it the focus
    control.installEventFilter(_WheelNeedsFocus(control))
