# SPDX-License-Identifier: Apache-2.0
"""The numbers of the slice under the image."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .components import soon


class MetricTile(QtWidgets.QFrame):
    """A name and its value on one line."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Tile")
        lay = QtWidgets.QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 4, 0)  # no box, only a line on its left
        lay.setSpacing(6)
        self.name = QtWidgets.QLabel("")
        self.name.setObjectName("TileLabel")
        self.value = QtWidgets.QLabel("")
        self.value.setObjectName("TileValue")
        lay.addWidget(self.name)
        lay.addWidget(self.value, 1)

    def width_around(self) -> int:
        """How much wider the tile is than its value: the name, which stands before it, and the margins."""
        return self.minimumSizeHint().width() - self.value.minimumSizeHint().width()


class MetricGrid(QtWidgets.QWidget):
    """Grid of label/value tiles filled from ``((label, value), ...)``.

    ``columns`` is the most tiles per row. When the grid is too narrow for that many, it reflows into
    fewer columns (down to half of ``columns``) instead of squeezing the numbers.

    ``longest`` are the longest values to expect. Every tile keeps room for them, so that the number of rows, and with
    it the height, depends on the width of the grid and not on the values it shows now."""

    def __init__(self, columns: int = 3, parent: QtWidgets.QWidget | None = None, longest: Iterable[str] = ()) -> None:
        super().__init__(parent)
        self._columns = columns
        self._longest = tuple(longest)
        self._longest_width = 0  # in the font and on the screen of ``_measured_for``
        self._measured_for: tuple[object, ...] | None = None
        self._min_columns = max(1, (columns + 1) // 2)
        self._shown_columns = columns
        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        self._tiles: list[MetricTile] = []

    def pairs(self) -> list[tuple[str, str]]:
        return [(t.name.text(), t.value.text()) for t in self._tiles if not t.isHidden()]

    def column_count(self) -> int:
        return self._shown_columns

    def set_metrics(self, pairs: Iterable[tuple[str, str]]) -> None:
        pairs = list(pairs)
        while len(self._tiles) < len(pairs):
            tile = MetricTile()
            n = len(self._tiles)
            self._grid.addWidget(tile, n // self._shown_columns, n % self._shown_columns)
            self._tiles.append(tile)
        for tile, (name, value) in zip(self._tiles, pairs, strict=False):  # spare tiles are hidden below
            tile.name.setText(name)
            tile.value.setText(value)
            tile.setVisible(True)
        for tile in self._tiles[len(pairs) :]:
            tile.setVisible(False)
        # new values may need wider tiles: reflow once the tiles have taken the new text
        soon(self, self._reflow_to_width)

    def _reflow_to_width(self) -> None:
        self._reflow(self.width())

    def _room_for_longest(self) -> int:
        """The width of the widest of ``longest``. Measuring takes long for something done at every slice, so it is
        done again only when the font (also through the stylesheet) or the scale of the screen has changed."""
        value = self._tiles[0].value  # they all have the same font
        now = (value.font().key(), value.logicalDpiX(), value.devicePixelRatioF())
        if now != self._measured_for:
            text = value.fontMetrics()
            widest = max((text.size(0, v).width() for v in self._longest), default=0)
            self._longest_width = widest + 1  # unlike digits next to each other can take a little more room
            self._measured_for = now
        return self._longest_width

    def _row_width(self, columns: int) -> int:
        """The width that ``columns`` columns need. Each is as wide as its widest tile: the names differ in length."""
        gaps = (columns - 1) * self._grid.horizontalSpacing()
        if not self._tiles:
            return gaps
        room = self._room_for_longest()
        widths = [max(t.minimumSizeHint().width(), t.width_around() + room) for t in self._tiles]
        return gaps + sum(max(widths[c::columns], default=0) for c in range(columns))

    def _reflow(self, width: int) -> None:
        columns = self._columns
        while columns > self._min_columns and self._row_width(columns) > width:
            columns -= 1
        shown = max(1, sum(1 for t in self._tiles if not t.isHidden()))
        rows = -(-shown // columns)
        while columns > self._min_columns and -(-shown // (columns - 1)) == rows:
            columns -= 1  # same number of rows, fuller last row: 3 + 3, not 5 + 1
        if columns == self._shown_columns:
            return
        self._shown_columns = columns
        for tile in self._tiles:
            self._grid.removeWidget(tile)
        for n, tile in enumerate(self._tiles):
            self._grid.addWidget(tile, n // columns, n % columns)
        for c in range(self._columns):  # columns left over from the wider layout take no space
            self._grid.setColumnStretch(c, 1 if c < columns else 0)

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return QtCore.QSize(min(hint.width(), self._row_width(self._min_columns)), hint.height())

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._reflow(event.size().width())
