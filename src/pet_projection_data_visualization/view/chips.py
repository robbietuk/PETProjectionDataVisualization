# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The labels above the image: pills that are shortened when the window is narrow."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .components import ElidedLabel
from .theme import CHIP_HEIGHT


class Chip(QtWidgets.QFrame):
    """A pill with one line of text, which a ``ChipRow`` can shorten. The padding is in the layout margins
    (not in the label's stylesheet, which Qt leaves out of the label's size hint), and the height is at
    least ``CHIP_HEIGHT``, which the stylesheet's radius (``CHIP_HEIGHT / 2``) is made for."""

    def __init__(self, text: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Chip")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 10, 2)
        self.label = ElidedLabel(text)
        self.label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.label)
        self.setMinimumHeight(CHIP_HEIGHT)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Fixed, QtWidgets.QSizePolicy.Policy.Fixed)

    @override
    def sizeHint(self) -> QtCore.QSize:
        return super().sizeHint().expandedTo(self.minimumSize())


class ChipRow(QtWidgets.QWidget):
    """Chips side by side, at the right. When they do not fit, the longest ones are shortened, with the whole text in
    the tooltip, so that long texts never make the window wider. A title beside it gives way first if it has
    a small size hint (see ``YieldingLabel``)."""

    SPACING = 6

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)
        self._chips: list[Chip] = []

    def texts(self) -> list[str]:
        return [c.label.text() for c in self._shown()]

    def set_chips(self, texts: Iterable[str]) -> None:
        texts = list(texts)
        while len(self._chips) < len(texts):
            self._chips.append(Chip("", self))
        for chip, text in zip(self._chips, texts, strict=False):  # spare chips are hidden below
            chip.label.setText(text)
            chip.setVisible(True)
        for chip in self._chips[len(texts) :]:
            chip.setVisible(False)
        self.updateGeometry()  # the chips are placed once their new sizes are known, see ``event``

    def _shown(self) -> list[Chip]:
        return [chip for chip in self._chips if not chip.isHidden()]

    def _size(self, widths: list[int]) -> QtCore.QSize:
        height = max((chip.sizeHint().height() for chip in self._shown()), default=CHIP_HEIGHT)
        return QtCore.QSize(sum(widths) + self.SPACING * max(0, len(widths) - 1), height)

    @override
    def sizeHint(self) -> QtCore.QSize:
        return self._size([chip.sizeHint().width() for chip in self._shown()])

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        return self._size([chip.minimumSizeHint().width() for chip in self._shown()])

    def _place(self) -> None:
        """Give each chip its width, or, if they do not fit, limit the longest ones to one common width."""
        chips = self._shown()
        widths = [chip.sizeHint().width() for chip in chips]
        space = self.width() - self.SPACING * max(0, len(chips) - 1)
        limit = space
        for i, width in enumerate(ordered := sorted(widths)):
            limit = (space - sum(ordered[:i])) // (len(ordered) - i)  # for this chip and the longer ones
            if width > limit:
                break
        else:
            limit = max(widths, default=0)
        x = 0
        for chip, wanted in zip(chips, widths, strict=True):
            width = min(wanted, max(limit, chip.minimumSizeHint().width()))
            chip.setGeometry(x, (self.height() - chip.sizeHint().height()) // 2, width, chip.sizeHint().height())
            x += width + self.SPACING

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place()

    @override
    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._place()

    @override
    def event(self, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.LayoutRequest:  # a chip has another size, such as with another font
            self._place()
            self.updateGeometry()
        return super().event(event)
