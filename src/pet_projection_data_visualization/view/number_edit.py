# SPDX-License-Identifier: Apache-2.0
"""The text box for a number of any size, such as a colour level."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..viewmodel.formatting import format_number
from .components import silently


class NumberEdit(QtWidgets.QLineEdit):
    """A floating-point field that accepts any magnitude, including scientific notation (``1e-8``).

    A ``QDoubleSpinBox`` has a fixed number of decimals, so small values (normalisation factors,
    scatter estimates) would display as zero. ``textCommitted(str)`` fires when the user commits a
    changed text (Enter or focus-out); the view model decides whether it is a number, and answers with the
    value to show (``set_value``), also when that is the old one.
    ``set_value`` updates the text without firing ``textCommitted``; while the user types, the text stays, and
    the new value is what ``cancel_typing`` puts back.
    """

    textCommitted = QtCore.Signal(str)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._value_text = ""  # the last value set
        self.editingFinished.connect(self._commit)

    def set_value(self, value: float) -> None:
        self._value_text = format_number(value)
        if not self.is_typing():
            self._show_value()

    def is_typing(self) -> bool:
        return self.hasFocus() and self.isModified()

    def cancel_typing(self) -> None:
        """Put the value back in place of what was typed."""
        self._show_value()

    def _show_value(self) -> None:
        self.setModified(False)
        if self.text() == self._value_text:
            return
        silently(self, lambda: self.setText(self._value_text))
        if self.hasFocus():
            self.selectAll()  # the next key replaces the number, instead of adding to one that has just changed

    def _commit(self) -> None:
        text = self.text().strip()
        if text == self._value_text:  # focus-out without an edit
            self._show_value()
            return
        self.setModified(False)  # typing is done: the answer to textCommitted is shown
        self.textCommitted.emit(text)
