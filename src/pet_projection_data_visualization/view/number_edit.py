# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the box for a number of any magnitude, such as a colour level."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..viewmodel.formatting import format_number, parse_number
from . import components as ui
from ._compat import override

LONGEST_NUMBER = "-1.23457e+08"  # that format_number usually makes


class NumberEdit(QtWidgets.QLineEdit):
    """A floating-point field that accepts any magnitude, including scientific notation (``1e-8``).

    A ``QDoubleSpinBox`` has a fixed number of decimals, so small values (normalisation factors,
    scatter estimates) would display as zero. ``valueEdited(float)`` fires when the user commits a
    valid number (Enter or focus-out); invalid text is put back to the last shown value.
    ``set_value`` updates the text without firing ``valueEdited``; while the user types, the text stays, and
    the new value is what invalid text is put back to.
    """

    valueEdited = QtCore.Signal(float)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)
        self._value_text = ""  # the last value set
        self.editingFinished.connect(self._commit)

    @override
    def sizeHint(self) -> QtCore.QSize:
        """As wide as the longest usual number: without its first characters it would read as another one."""
        hint, metrics = super().sizeHint(), self.fontMetrics()
        # Qt's own hint is for 17 times the letter x
        room = hint.width() - 17 * metrics.horizontalAdvance("x")
        hint.setWidth(room + metrics.horizontalAdvance(LONGEST_NUMBER) + 4)
        return hint

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        return self.sizeHint()

    def set_value(self, value: float) -> None:
        self._value_text = format_number(value)
        if not (self.hasFocus() and self.isModified()):
            self._show_value()

    def _show_value(self) -> None:
        self.setModified(False)
        if self.text() == self._value_text:
            return
        ui.silently(self, lambda: self.setText(self._value_text))
        if self.hasFocus():
            self.selectAll()  # the next key replaces the number, instead of adding to one that has just changed

    def _commit(self) -> None:
        text = self.text().strip()
        value = parse_number(text)
        if text == self._value_text or value is None:  # focus-out without an edit, or not a number
            self._show_value()
            return
        self.setModified(False)  # typing is done: the answer to valueEdited is shown
        self.valueEdited.emit(value)
