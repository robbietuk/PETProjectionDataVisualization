# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Reusable widgets. None knows about the view model; the window wires them to it.

Shared behaviour is written once:
* ``ChoiceControl`` is the common interface of every control that picks one value from a
  ``ChoiceOptions`` (``SegmentedControl``, ``ChoiceCombo``): ``choiceChanged(value)`` fires for user
  input only, ``set_choice(value)`` updates silently.
* ``soon`` runs a function a moment later, for work that has to wait until the layout has settled.
* ``silently`` runs a widget update with its signals blocked (used by every programmatic update).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Generator, Hashable, Iterable
from typing import Generic, TypeVar

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel.formatting import format_number, parse_number
from ..viewmodel.options import ChoiceOptions
from ._compat import override
from .label_text import ZERO_WIDTH_SPACE, as_plain_text, breakable
from .slider import JumpSlider, LimitLabel
from .styling import draw_focus_line, theme_colours
from .theme import GAP, PAD
from .wheel import wheel_needs_focus

T = TypeVar("T", bound=Hashable)


@contextlib.contextmanager
def wait_cursor() -> Generator[None, None, None]:
    """Show the busy cursor while a command runs (reading a slice or a whole data set can take a while)."""
    QtWidgets.QApplication.setOverrideCursor(QtGui.QCursor(QtCore.Qt.CursorShape.WaitCursor))
    try:
        yield
    finally:
        QtWidgets.QApplication.restoreOverrideCursor()


def soon(owner: QtCore.QObject, fn: Callable[[], object]) -> None:
    """Run ``fn`` once the events now waiting are handled, unless ``owner`` is deleted first. The timer belongs to
    ``owner``: ``QTimer.singleShot`` keeps ``fn``, and so the whole window, after ``owner`` is deleted."""
    timer = QtCore.QTimer(owner)
    timer.setSingleShot(True)
    timer.timeout.connect(fn)
    timer.timeout.connect(timer.deleteLater)
    timer.start(0)


def silently(widget: QtWidgets.QWidget, fn: Callable[[], object]) -> None:
    """Run ``fn`` with the widget's signals blocked."""
    was = widget.blockSignals(True)
    try:
        fn()
    finally:
        widget.blockSignals(was)


class ChoiceControl(QtWidgets.QWidget, Generic[T]):
    """Interface + shared state for choice widgets."""

    choiceChanged = QtCore.Signal(object)  # emits a ``T``

    def __init__(self, options: ChoiceOptions[T], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.options = options

    def set_choice(self, value: T) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def choice(self) -> T | None:  # pragma: no cover - interface
        raise NotImplementedError


class PrimaryButton(QtWidgets.QPushButton):
    """The main action of a page or window, filled with the accent colour."""

    def __init__(self, text: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setProperty("variant", "primary")

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        if self.hasFocus():
            draw_focus_line(self)


COMPACT_BUTTON_PAD = 10  # each side of a compact button's text, frame included


class CompactButton(QtWidgets.QPushButton):
    """A push button no wider than its text (and icon) plus ``COMPACT_BUTTON_PAD`` on each side.

    Fusion and the Windows styles give every push button with text at least 75–80 px. Without the app's
    stylesheet (which has its own ``min-width``), a toolbar row of ‹ › ▶ and Bin | Sum | Mean | Max made
    the window wider than a laptop screen on Windows. The narrower of the style's hint and the text width
    wins, so the stylesheet's own sizes are kept."""

    def text_width(self) -> int:
        width = self.fontMetrics().horizontalAdvance(self.text())
        if not self.icon().isNull():
            width += self.iconSize().width() + 4
        return width + 2 * COMPACT_BUTTON_PAD

    @override
    def sizeHint(self) -> QtCore.QSize:
        hint = super().sizeHint()
        return QtCore.QSize(min(hint.width(), self.text_width()), hint.height())

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return QtCore.QSize(min(hint.width(), self.text_width()), hint.height())

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        if self.hasFocus() and self.isChecked():
            draw_focus_line(self, inset=1.5)  # the label nearly fills the height


class _SegmentButton(CompactButton):
    """A segment of a ``SegmentedControl``. The checked one is drawn bold (stylesheet), so the size hints
    leave room for the bold label: choosing a segment never clips its text."""

    def _bold_extra(self) -> int:
        bold = QtGui.QFont(self.font())
        bold.setBold(True)
        text = self.text()
        return max(0, QtGui.QFontMetrics(bold).horizontalAdvance(text) - self.fontMetrics().horizontalAdvance(text))

    @override
    def sizeHint(self) -> QtCore.QSize:
        hint = super().sizeHint()
        return QtCore.QSize(hint.width() + self._bold_extra(), hint.height())

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return QtCore.QSize(hint.width() + self._bold_extra(), hint.height())


class SegmentedControl(ChoiceControl[T]):
    def __init__(self, options: ChoiceOptions[T], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(options, parent)
        frame = QtWidgets.QFrame(self)
        frame.setObjectName("Segmented")
        row = QtWidgets.QHBoxLayout(frame)
        self._frame_row = row
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: list[QtWidgets.QPushButton] = []
        for i, label in enumerate(options.labels):
            b = _SegmentButton(label)
            b.setCheckable(True)
            b.setProperty("segment", "true")
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self._group.addButton(b, i)
            row.addWidget(b, 1)
            self._buttons.append(b)
        self._group.idClicked.connect(self._on_clicked)

    def _on_clicked(self, i: int) -> None:
        self.choiceChanged.emit(self.options.value_at(i))

    @override
    def set_choice(self, value: T) -> None:
        self._buttons[self.options.index_of(value)].setChecked(True)

    @override
    def choice(self) -> T | None:
        i = self._group.checkedId()
        return self.options.value_at(i) if i >= 0 else None

    def set_choice_tooltip(self, value: T, tip: str) -> None:
        self._buttons[self.options.index_of(value)].setToolTip(tip)

    def set_choice_enabled(self, value: T, enabled: bool) -> None:
        self._buttons[self.options.index_of(value)].setEnabled(enabled)

    def set_compact(self) -> None:
        """Draw the control as tall as a compact toolbar row (thinner frame, less padding)."""
        self._frame_row.setContentsMargins(1, 1, 1, 1)
        for b in self._buttons:
            # not "true": that rule's min-width would let the layout squeeze a segment below its label
            b.setProperty("compact", "segment")


class ComboBox(QtWidgets.QComboBox):
    """A combo box whose list has the colours of the viewer's theme all round: its frame is a window of its own that no
    stylesheet reaches, so it would show the colours of the application."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        # Qt's own delegate draws the entries like a menu, with the ``QComboBox::item`` rules of the caller's stylesheet
        self.setItemDelegate(QtWidgets.QStyledItemDelegate(self))

    @override
    def showPopup(self) -> None:
        self.view().window().setPalette(theme_colours(self))
        super().showPopup()


class ChoiceCombo(ChoiceControl[T]):
    def __init__(self, options: ChoiceOptions[T], parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(options, parent)
        self._combo = ComboBox()
        self._combo.addItems(list(options.labels))
        wheel_needs_focus(self._combo)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._combo)
        self.setFocusProxy(self._combo)
        self._combo.activated.connect(self._on_activated)

    def _on_activated(self, i: int) -> None:
        self.choiceChanged.emit(self.options.value_at(i))

    @override
    def set_choice(self, value: T) -> None:
        silently(self._combo, lambda: self._combo.setCurrentIndex(self.options.index_of(value)))

    @override
    def choice(self) -> T:
        return self.options.value_at(self._combo.currentIndex())


class Card(QtWidgets.QFrame):
    """Titled container. Add content with ``card.body.addWidget(...)``."""

    def __init__(self, title: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(PAD, PAD - 2, PAD, PAD)
        lay.setSpacing(GAP - 2)
        self.title_label = QtWidgets.QLabel(title.upper())
        self.title_label.setObjectName("CardTitle")
        self.title_label.setWordWrap(True)  # a long title (e.g. a frozen LOR's) wraps instead of widening the window
        self.title_label.setVisible(bool(title))
        lay.addWidget(self.title_label)
        self.body = QtWidgets.QVBoxLayout()
        self.body.setSpacing(8)
        lay.addLayout(self.body)
        self._outer = lay

    def set_vertical_padding(self, pad: int) -> None:
        """Less padding above and below the content, for a slim card such as the slice toolbar."""
        self._outer.setContentsMargins(PAD, pad, PAD, pad)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title.upper())
        self.title_label.setVisible(bool(title))


class Switch(QtWidgets.QCheckBox):
    """A check box drawn as a switch: the stylesheet draws the track, and this the knob, whose side shows the
    state without relying on the colour."""

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        option = QtWidgets.QStyleOptionButton()
        self.initStyleOption(option)
        track = QtCore.QRectF(
            self.style().subElementRect(QtWidgets.QStyle.SubElement.SE_CheckBoxIndicator, option, self)
        )
        radius = track.height() / 2
        x = track.right() - radius if self.isChecked() else track.left() + radius
        role = QtGui.QPalette.ColorRole
        colour = self.palette().color(role.HighlightedText if self.isChecked() else role.PlaceholderText)
        colour.setAlphaF(1.0 if self.isEnabled() else 0.4)
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            painter.drawEllipse(QtCore.QPointF(x, track.center().y()), radius - 3, radius - 3)
        finally:
            painter.end()


_SpinPart = QtWidgets.QStyle.SubControl


class SpinBox(QtWidgets.QSpinBox):
    """A spin box with small chevrons for its buttons (Fusion draws broken lines once a stylesheet gives the
    box a border, and a stylesheet can only draw arrows from image files).

    It also places its own text: with a stylesheet, some Qt versions (6.11.3, 6.12.0) make the text of a box
    without buttons 1 px wide, so the box looks empty.

    A typed number counts at Enter or when the focus leaves, not at every digit; buttons, arrow keys and the
    wheel count at once."""

    _EDGE = 7  # the border and padding of a compact box in the stylesheet

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setKeyboardTracking(False)
        self.valueChanged.connect(self._typing_done)
        self.editingFinished.connect(self._typing_done)

    def _typing_done(self) -> None:
        self.lineEdit().setModified(False)

    def show_value(self, lo: int, hi: int, value: int) -> None:
        """Set the range and the value, but leave a number that is being typed in the box."""
        line = self.lineEdit()
        typing = self.hasFocus() and line.isModified()
        if typing and (lo, hi, value) == (self.minimum(), self.maximum(), self.value()):
            return
        text, cursor = line.text(), line.cursorPosition()
        start, length = line.selectionStart(), line.selectionLength()
        self.setRange(lo, hi)
        self.setValue(value)
        if typing:  # setValue replaced the text
            line.setText(text)
            line.setCursorPosition(cursor)
            if length:
                line.setSelection(start, length)
            line.setModified(True)
        elif self.hasFocus() and line.text() != text:
            line.selectAll()  # the next key replaces the number, instead of adding to one that has just changed

    @override
    def event(self, event: QtCore.QEvent) -> bool:
        handled = super().event(event)  # Qt places the text again on several events: resize, show, style change
        self._place_text()
        return handled

    def _place_text(self) -> None:
        field = self._part(_SpinPart.SC_SpinBoxEditField)
        field.setLeft(max(field.left(), self._EDGE))
        field.setRight(
            self._part(_SpinPart.SC_SpinBoxUp).left() if self._has_buttons() else self.width() - self._EDGE - 1
        )
        if self.lineEdit().geometry() != field:
            self.lineEdit().setGeometry(field)

    def _has_buttons(self) -> bool:
        return self.buttonSymbols() != QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons

    def _part(self, part: QtWidgets.QStyle.SubControl) -> QtCore.QRect:
        option = QtWidgets.QStyleOptionSpinBox()
        self.initStyleOption(option)
        return self.style().subControlRect(QtWidgets.QStyle.ComplexControl.CC_SpinBox, option, part, self)

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        super().paintEvent(event)
        if not self._has_buttons():
            return
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QPen(self.palette().color(QtGui.QPalette.ColorRole.Text), 1.4))
            for button, tip in ((_SpinPart.SC_SpinBoxUp, -1.5), (_SpinPart.SC_SpinBoxDown, 1.5)):
                at = QtCore.QRectF(self._part(button)).center()
                painter.drawPolyline(
                    [at + QtCore.QPointF(-3, -tip), at + QtCore.QPointF(0, tip), at + QtCore.QPointF(3, -tip)]
                )
        finally:
            painter.end()


class LabeledRow(QtWidgets.QWidget):
    """Caption on the left, any control on the right (used for display options). Screen readers read the caption as
    the control's name."""

    def __init__(self, caption: str, control: QtWidgets.QWidget, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.caption = QtWidgets.QLabel(caption)
        self.caption.setObjectName("Muted")
        self.caption.setBuddy(control.focusProxy() or control)  # the part that gets the focus is the one that is read
        row.addWidget(self.caption)
        row.addStretch(1)
        row.addWidget(control)
        self.control = control


class ElidedLabel(QtWidgets.QLabel):
    """One-line label that shows ``…`` instead of being cut off, and can shrink to a few characters.

    ``text()`` keeps the full text; the tooltip shows it when the label is elided. A text with details always has
    them as its tooltip."""

    _details = ""

    def __init__(self, text: str = "", parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # as it is painted
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Fixed)

    @override
    def setText(self, text: str, /) -> None:
        self.set_text_and_details(text, "")

    def set_text_and_details(self, text: str, details: str) -> None:
        """Show ``text``, with ``details`` as the tooltip (such as the path of a file whose name is shown)."""
        super().setText(text)
        self._details = details
        self._update_tooltip()

    def is_elided(self) -> bool:
        return self._elided_text() != self.text()

    def _elided_text(self) -> str:
        return self.fontMetrics().elidedText(
            self.text(), QtCore.Qt.TextElideMode.ElideRight, self.contentsRect().width()
        )

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return QtCore.QSize(min(hint.width(), self.fontMetrics().horizontalAdvance("Mmm…")), hint.height())

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        try:
            painter.drawText(
                self.contentsRect(), int(self.alignment() | QtCore.Qt.AlignmentFlag.AlignVCenter), self._elided_text()
            )
        finally:
            painter.end()

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_tooltip()

    def _update_tooltip(self) -> None:
        self.setToolTip(as_plain_text(self._details or (self.text() if self.is_elided() else "")))


class YieldingLabel(ElidedLabel):
    """An ``ElidedLabel`` that gets only the room that its neighbours leave: add it to a layout with a stretch."""

    @override
    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSizeHint()


class ElidedButton(QtWidgets.QPushButton):
    """A button that shortens a long text in its middle, so that both ends of a file name stay readable.

    ``full_text`` keeps the whole text, which is not read for ``&`` shortcuts."""

    def __init__(self, text: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.full_text = text
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        self._show_text(text)

    def _show_text(self, text: str) -> None:
        self.setText(text.replace("&", "&&"))

    def _fit_text(self) -> None:
        option = QtWidgets.QStyleOptionButton()
        self.initStyleOption(option)
        room = self.style().subElementRect(QtWidgets.QStyle.SubElement.SE_PushButtonContents, option, self).width()
        self._show_text(self.fontMetrics().elidedText(self.full_text, QtCore.Qt.TextElideMode.ElideMiddle, room))

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_text()

    @override
    def changeEvent(self, event: QtCore.QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QtCore.QEvent.Type.FontChange, QtCore.QEvent.Type.StyleChange):
            self._fit_text()


class CopyableLabel(QtWidgets.QLabel):
    """A wrapping label for a message with a path, which can be selected and copied. The text is ``breakable``;
    what is copied is the text without the invisible break characters, so that a copied path works."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)

    def set_message(self, text: str) -> None:
        self.setText(breakable(text))

    def _copy(self, mode: QtGui.QClipboard.Mode = QtGui.QClipboard.Mode.Clipboard) -> None:
        if self.hasSelectedText():
            text = self.selectedText().replace(ZERO_WIDTH_SPACE, "").replace("\u2029", "\n")  # Qt's line break
            QtGui.QGuiApplication.clipboard().setText(text, mode)

    def _select_all(self) -> None:
        key, control = QtCore.Qt.Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier
        self.keyPressEvent(QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, control))

    def _share_selection(self) -> None:
        """Linux: what is selected can be pasted with a middle click."""
        if QtGui.QGuiApplication.clipboard().supportsSelection():
            self._copy(QtGui.QClipboard.Mode.Selection)

    @override
    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.matches(QtGui.QKeySequence.StandardKey.Copy):
            self._copy()
            event.accept()
            return
        super().keyPressEvent(event)
        if event.matches(QtGui.QKeySequence.StandardKey.SelectAll):
            self._share_selection()

    @override
    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        super().mouseReleaseEvent(event)
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._share_selection()

    @override
    def contextMenuEvent(self, event: QtGui.QContextMenuEvent) -> None:
        """The label's own menu, with a Copy that leaves out the break characters."""
        menu = QtWidgets.QMenu(self)
        menu.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        copy = menu.addAction("Copy")
        copy.setEnabled(self.hasSelectedText())
        copy.triggered.connect(lambda: self._copy())
        menu.addAction("Select All").triggered.connect(lambda: self._select_all())
        menu.popup(event.globalPos())
        event.accept()


class MetricTile(QtWidgets.QFrame):
    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Tile")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(10, 4, 4, 4)  # no box, only a line on its left
        lay.setSpacing(2)
        self.name = QtWidgets.QLabel("")
        self.name.setObjectName("TileLabel")
        self.value = QtWidgets.QLabel("")
        self.value.setObjectName("TileValue")
        lay.addWidget(self.name)
        lay.addWidget(self.value)

    def width_around(self) -> int:
        """How much wider the tile is than its texts."""
        return self.minimumSizeHint().width() - max(
            self.name.minimumSizeHint().width(), self.value.minimumSizeHint().width()
        )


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

    def _tile_width(self) -> int:
        if not self._tiles:
            return 0
        reserved = self._tiles[0].width_around() + self._room_for_longest()
        return max(reserved, *(t.minimumSizeHint().width() for t in self._tiles))

    def _row_width(self, columns: int) -> int:
        return columns * self._tile_width() + (columns - 1) * self._grid.horizontalSpacing()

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


class Banner(QtWidgets.QFrame):
    """Inline, dismissable error message (replaces modal error dialogs)."""

    dismissed = QtCore.Signal()

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Banner")
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(12, 8, 6, 8)
        self.label = QtWidgets.QLabel("")
        self.label.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # it may hold a file name
        self.label.setWordWrap(True)
        close = QtWidgets.QPushButton("✕")
        close.setToolTip("Dismiss")
        close.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        close.clicked.connect(self.dismissed)
        row.addWidget(self.label, 1)
        row.addWidget(close)
        self.setVisible(False)

    def show_message(self, text: str | None) -> None:
        self.label.setText(breakable(text or ""))  # a long file name must not widen the window
        self.label.setAccessibleName(text or "")  # without the breaks, which a screen reader might read out
        self.setVisible(bool(text))


class EmptyState(QtWidgets.QWidget):
    """Shown before any data is loaded."""

    def __init__(self, title: str, hint: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyState")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.setSpacing(10)
        self.title_label = QtWidgets.QLabel(title)
        self.title_label.setObjectName("EmptyTitle")
        self.hint_label = QtWidgets.QLabel(hint)
        self.hint_label.setObjectName("EmptyHint")
        self.hint_label.setWordWrap(True)  # long hints wrap instead of widening the window
        for lbl in (self.title_label, self.hint_label):
            lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(lbl)
        # not ``self.actions``: that would shadow QWidget.actions()
        self.action_row = QtWidgets.QHBoxLayout()
        self.action_row.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lay.addLayout(self.action_row)

    def add_action(self, text: str, slot: Callable[[], object], primary: bool = False) -> QtWidgets.QPushButton:
        b = PrimaryButton(text) if primary else QtWidgets.QPushButton(text)
        b.clicked.connect(lambda _=False: slot())
        self.action_row.addWidget(b)
        return b


PLAY_TEXT, PAUSE_TEXT = "▶", "❚❚"
WIDEST_AXIS_LABEL = "Tangential position"


class _AxisLabel(QtWidgets.QLabel):
    """The name of a toolbar row, as wide as the widest name, so the rows' controls line up."""

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return QtCore.QSize(
            max(hint.width(), self.fontMetrics().horizontalAdvance(WIDEST_AXIS_LABEL) + 8), hint.height()
        )

    @override
    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSizeHint().expandedTo(super().sizeHint())


class AxisRowControl(QtWidgets.QWidget):
    """One compact row of the slice toolbar: name, ‹ value box ›, slider between its lowest and highest value, play
    button and, optionally, an extra control on the right (the TOF row's Bin | Sum | Mean | Max).

    ``userChanged(value)``, ``stepRequested(±1)`` and ``playClicked()`` fire for user input only;
    ``show_row`` updates every widget without firing them."""

    userChanged = QtCore.Signal(int)
    stepRequested = QtCore.Signal(int)
    playClicked = QtCore.Signal()

    def __init__(self, extra: QtWidgets.QWidget | None = None, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._label = _AxisLabel("")
        self._label.setObjectName("Muted")
        self._prev = self._small_button("‹")
        self._next = self._small_button("›")
        self._spin = SpinBox()
        self._spin.setProperty("compact", "true")  # less padding: three rows must not eat the image
        self._spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)  # ‹ and › are beside it
        self._spin.setMinimumWidth(64)
        self._slider = JumpSlider()
        self._slider.setMinimumWidth(80)
        self._slider.installEventFilter(self)
        self._lowest = LimitLabel(QtCore.Qt.AlignmentFlag.AlignRight)
        self._highest = LimitLabel(QtCore.Qt.AlignmentFlag.AlignLeft)
        self._play = CompactButton(PLAY_TEXT)
        self._play.setCheckable(True)
        self._play.setProperty("compact", "true")
        self._play.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self._label)
        row.addWidget(self._prev)
        row.addWidget(self._spin)
        row.addWidget(self._next)
        row.addWidget(self._lowest)
        row.addWidget(self._slider, 1)
        row.addWidget(self._highest)
        row.addWidget(self._play)
        self.extra = extra
        if extra is not None:
            if isinstance(extra, SegmentedControl):
                extra.set_compact()  # as tall as the rest of the row
            row.addWidget(extra)
        self._slider.valueChanged.connect(self._spin.setValue)
        self._spin.valueChanged.connect(self._slider.setValue)
        self._spin.valueChanged.connect(self.userChanged)
        self._prev.clicked.connect(lambda _=False: self.stepRequested.emit(-1))
        self._next.clicked.connect(lambda _=False: self.stepRequested.emit(+1))
        self._play.clicked.connect(lambda _=False: self.playClicked.emit())

    @staticmethod
    def _small_button(text: str) -> QtWidgets.QPushButton:
        b = CompactButton(text)
        b.setProperty("variant", "ghost")
        b.setProperty("compact", "true")
        b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        return b

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self._slider and event.type() == QtCore.QEvent.Type.Wheel:
            self._spin.interpretText()  # the wheel does not move the focus: it goes on from a number just typed
        return super().eventFilter(watched, event)

    @property
    def play_button(self) -> QtWidgets.QPushButton:
        return self._play

    def show_row(
        self, label: str, lo: int, hi: int, value: int, enabled: bool, can_play: bool, play_tip: str, playing: bool
    ) -> None:
        def apply() -> None:
            self._slider.setRange(lo, hi)
            self._slider.setValue(value)
            self._spin.show_value(lo, hi, value)

        silently(self._slider, lambda: silently(self._spin, apply))
        self._label.setText(label)
        self._lowest.setText(str(lo))
        self._highest.setText(str(hi))
        for w in (self._label, self._spin, self._lowest, self._slider, self._highest):
            w.setToolTip(f"{label}: {lo} – {hi}")
            w.setEnabled(enabled)
        self._spin.setAccessibleName(label)
        self._slider.setAccessibleName(label)
        self._prev.setToolTip(f"{label}: previous")
        self._next.setToolTip(f"{label}: next")
        self._prev.setAccessibleName(f"{label}: previous")
        self._next.setAccessibleName(f"{label}: next")
        # at the end of the axis a focused button stays enabled: disabling it would move the focus on, and the
        # next Space would do something else
        self._prev.setEnabled(enabled and (value > lo or self._prev.hasFocus()))
        self._next.setEnabled(enabled and (value < hi or self._next.hasFocus()))
        silently(self._play, lambda: self._play.setChecked(playing))
        self._play.setText(PAUSE_TEXT if playing else PLAY_TEXT)
        self._play.setEnabled(can_play or playing)
        self._play.setToolTip(play_tip)
        self._play.setAccessibleName(f"{label}: {'pause' if playing else 'play'}")


class StackingRow(QtWidgets.QWidget):
    """Two groups of controls side by side, or, where there is no room for that, the first above the second.
    ``first`` is a layout whose own items turn from a column into a row when it is on top, to save height.
    Side by side, ``second`` keeps ``spare`` pixels more than its least width, for sliders that can be aimed at."""

    def __init__(
        self,
        first: QtWidgets.QBoxLayout,
        second: QtWidgets.QLayout,
        spacing: int,
        spare: int = 0,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._first = first
        self._spare = spare
        self._side_by_side, self._stacked_spacing = spacing, 6
        self._row = QtWidgets.QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(spacing)
        self._row.addLayout(first)
        self._row.addLayout(second, 1)
        self._second = second

    @property
    def stacked(self) -> bool:
        return self._row.direction() == QtWidgets.QBoxLayout.Direction.TopToBottom

    def _needed(self) -> int:
        """The least width for the two groups side by side."""
        return self._first_width() + self._side_by_side + self._second.minimumSize().width() + self._spare

    def _first_width(self) -> int:
        """The least width of the first group as a column."""
        items = (self._first.itemAt(i) for i in range(self._first.count()))
        return max((item.minimumSize().width() for item in items if item is not None), default=0)

    def _fit(self) -> None:
        stack = self.width() < self._needed()
        if stack == self.stacked:
            return
        way = QtWidgets.QBoxLayout.Direction
        self._row.setDirection(way.TopToBottom if stack else way.LeftToRight)
        self._row.setSpacing(self._stacked_spacing if stack else self._side_by_side)
        self._first.setDirection(way.LeftToRight if stack else way.TopToBottom)
        self.updateGeometry()

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()  # the height as it is now; the width it can shrink to by stacking
        return QtCore.QSize(max(self._first_width(), self._second.minimumSize().width()), hint.height())

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit()


class SidePanel(QtWidgets.QScrollArea):
    """Vertically scrolling side panel whose width moves between the content's minimum and ``max_width``.

    It never scrolls horizontally, so it reports the content's minimum width (plus the vertical scroll bar)
    as its own minimum: a layout cannot squeeze it until controls are cut off. If the content needs more
    than ``max_width`` (large fonts), the maximum grows to fit it, and shrinks back when the content does."""

    def __init__(self, content: QtWidgets.QWidget, max_width: int, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_width = max_width
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Preferred, QtWidgets.QSizePolicy.Policy.Preferred)
        self.setMaximumWidth(max_width)
        self.setWidget(content)  # QScrollArea installs its event filter on the content

    def _chrome(self) -> int:
        return 2 * self.frameWidth() + self.verticalScrollBar().sizeHint().width()

    def _needed_width(self) -> int:
        content = self.widget()
        return (content.minimumSizeHint().width() if content is not None else 0) + self._chrome()

    def _fit_maximum(self) -> None:
        width = max(self._max_width, self._needed_width())
        if width != self.maximumWidth():
            self.setMaximumWidth(width)

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if watched is self.widget() and event.type() == QtCore.QEvent.Type.LayoutRequest:
            self._fit_maximum()  # the content's minimum may have changed (fonts, style, texts)
        return super().eventFilter(watched, event)

    @override
    def showEvent(self, event: QtGui.QShowEvent) -> None:
        self._fit_maximum()  # the content is polished by now, so its minimum is final
        super().showEvent(event)

    @override
    def changeEvent(self, event: QtCore.QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QtCore.QEvent.Type.StyleChange, QtCore.QEvent.Type.FontChange):
            self._fit_maximum()  # the frame and the scroll bar may have changed size

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(self._needed_width(), super().minimumSizeHint().height())

    @override
    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(self.maximumWidth(), super().sizeHint().height())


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
        self._value_text = ""  # the last value set
        self.editingFinished.connect(self._commit)

    def set_value(self, value: float) -> None:
        self._value_text = format_number(value)
        if not (self.hasFocus() and self.isModified()):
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
        value = parse_number(text)
        if text == self._value_text or value is None:  # focus-out without an edit, or not a number
            self._show_value()
            return
        self.setModified(False)  # typing is done: the answer to valueEdited is shown
        self.valueEdited.emit(value)


def section_label(title: str) -> QtWidgets.QLabel:
    """A small heading inside a flyout."""
    label = QtWidgets.QLabel(title)
    label.setObjectName("Section")
    return label
