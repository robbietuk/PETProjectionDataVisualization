# SPDX-License-Identifier: Apache-2.0
"""The cards of the plot column, and the splitter that stacks them.

One card, the scanner view, is always on screen: while the column is folded away it is lent to a ``CardSlot``
beside the image."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from . import components as ui
from ._compat import override
from .elevation import ShadowedSplitter, ShadowedWidget
from .theme import GAP

SLOT_WIDTH = 210  # of the card in the slot: its buttons fit beside each other


class PlotSplitter(ShadowedSplitter):
    """The cards of the plot column. While they scroll they would all sit at their minimum height, and the
    handles between them would do nothing: they then ask for some height to share."""

    TO_SHARE = 40

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        around, scrolls_in = self.contentsMargins(), self.parentWidget()
        least = super().minimumSizeHint() + QtCore.QSize(0, around.top() + around.bottom())
        if scrolls_in is None or least.height() <= scrolls_in.height():
            return least  # they fit: more would only make them scroll
        return least + QtCore.QSize(0, self.TO_SHARE)


class CardSlot(ShadowedWidget):
    """The place beside the image for the first card of ``column``. It keeps its width while the card is back in the
    column, which is then popped out over it: the image must not move."""

    def __init__(self, card: PlotCard, column: PlotSplitter) -> None:
        super().__init__()
        self._card, self._column = card, column
        self._heights: QtCore.QByteArray | None = None  # of the column's cards, from before the card left
        self.setFixedWidth(GAP + SLOT_WIDTH + 2)
        self._box = QtWidgets.QVBoxLayout(self)
        self._box.setContentsMargins(GAP, 4, 2, 8)
        self.shadows.add(card)
        self.setVisible(False)

    @property
    def holds_card(self) -> bool:
        return self._card.parentWidget() is self

    def take(self) -> None:
        if not self.holds_card:
            self._heights = self._column.saveState() if any(self._column.sizes()) else None
            shown = not self._card.isHidden()
            self._box.addWidget(self._card)
            self._card.setVisible(shown)

    def give_back(self) -> None:
        if self.holds_card:
            shown = not self._card.isHidden()
            self._column.insertWidget(0, self._card)
            self._card.setVisible(shown)
            if self._heights is not None:
                self._column.restoreState(self._heights)

    def heights(self) -> QtCore.QByteArray | None:
        """The state of the column with all its cards. None: it was never laid out."""
        return self._heights if self.holds_card else self._column.saveState()

    def restore_heights(self, state: QtCore.QByteArray) -> None:
        if self.holds_card:
            self._heights = state
        else:
            self._column.restoreState(state)
        self._column.setHandleWidth(GAP)  # not the one that an older version saved


class PlotCard(ui.Card):
    """A card whose minimum height has room for its wrapped captions: a splitter knows no height-for-width
    and would cut off the bottom of the plot."""

    def __init__(self, title: str) -> None:
        super().__init__(title)
        self.set_tight()

    def set_height_kept(self, kept: bool) -> None:
        """Take no more height than the content needs. (The splitter keeps its shares in the same policy.)"""
        size, policy = self.sizePolicy(), QtWidgets.QSizePolicy.Policy
        size.setVerticalPolicy(policy.Maximum if kept else policy.Preferred)
        self.setSizePolicy(size)

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        layout = self.layout()
        frame = self.contentsMargins()  # the card's border, which the layout does not count
        inner = self.width() - frame.left() - frame.right()
        needed = layout.minimumHeightForWidth(inner) if layout is not None else 0
        return QtCore.QSize(hint.width(), max(hint.height(), needed + frame.top() + frame.bottom()))

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.updateGeometry()  # the captions wrap differently
