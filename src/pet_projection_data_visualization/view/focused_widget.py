# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: which keys the focused widget needs itself, so that the window's shortcuts leave them alone."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from .keys import BACK_KEY, COLLAPSE_TOF_KEY
from .scanner_view import ScannerView


def uses_key(widget: QtWidgets.QWidget, key: QtCore.Qt.Key) -> bool:
    """Does ``widget`` (the focused one) have its own meaning for ``key``?"""
    Key = QtCore.Qt.Key
    text_entry = (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)
    if key == Key.Key_Space:  # opens a list, and presses a button: only Tab gives a button the focus
        return isinstance(widget, (*text_entry, QtWidgets.QComboBox, QtWidgets.QAbstractButton))
    if key == BACK_KEY:  # has its own order of what it does, wherever the focus is
        return False
    if key in (Key.Key_L, Key.Key_F, COLLAPSE_TOF_KEY):  # a letter: typed into text fields, type-ahead in combo boxes
        return isinstance(widget, (QtWidgets.QComboBox, *text_entry))
    if key in (Key.Key_PageUp, Key.Key_PageDown) and isinstance(widget, QtWidgets.QScrollArea):
        return True  # scrolls the flyout
    if key in (Key.Key_Left, Key.Key_Right) and isinstance(widget, ScannerView):
        return True  # turns the scanner
    if key in (Key.Key_Left, Key.Key_Right) and isinstance(widget, QtWidgets.QAbstractButton):
        return widget.group() is not None  # Tab reaches only the chosen segment; the arrows choose another
    return isinstance(widget, (QtWidgets.QAbstractSlider, QtWidgets.QComboBox, *text_entry))
