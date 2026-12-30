# SPDX-License-Identifier: Apache-2.0
"""The cards of the plot column, and the splitter that stacks them."""

from __future__ import annotations

from PySide6 import QtCore, QtGui

from . import components as ui
from ._compat import override
from .elevation import ShadowedSplitter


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


class PlotCard(ui.Card):
    """A card whose minimum height has room for its wrapped captions: a splitter knows no height-for-width
    and would cut off the bottom of the plot."""

    def __init__(self, title: str) -> None:
        super().__init__(title)
        self.set_tight()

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
