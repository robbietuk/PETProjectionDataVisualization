# SPDX-License-Identifier: Apache-2.0
"""A side column that folds away in a narrow window.

Docked, ``FoldingPanel`` shows its content like any other widget. Folded, it is only a slim tab at the edge;
clicking the tab pops the content out over its neighbours, and clicking it again puts it away. The pop-out stays
open while the rest of the window is used, because what it shows may follow the mouse (the profile plots do)."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .elevation import FloatingShadow
from .styling import draw_focus_line, theme_colours
from .theme import FLOATING, RADIUS_SMALL

TAB_WIDTH = 32
POPOUT_PAD = 12  # above and below the content of the pop-out; docked it lines up with its neighbours


class FoldTab(QtWidgets.QAbstractButton):
    """The slim button of a folded panel: its text runs upwards, above a chevron that points where the panel
    will go."""

    def __init__(self, text: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)  # a click leaves Space to the animation
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    @override
    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(TAB_WIDTH, self.fontMetrics().horizontalAdvance(self.text()) + 56)

    @override
    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        role = QtGui.QPalette.ColorRole
        colours = theme_colours(self)
        chosen = self.isChecked()
        line = role.Highlight if chosen else role.PlaceholderText if self.underMouse() else role.Mid
        ink = role.HighlightedText if chosen else role.ButtonText
        painter = QtGui.QPainter(self)
        try:
            painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            painter.setPen(QtGui.QPen(colours.color(line), 1))
            painter.setBrush(colours.color(role.Highlight if chosen else role.Button))
            painter.drawRoundedRect(
                QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), RADIUS_SMALL, RADIUS_SMALL
            )
            painter.setPen(QtGui.QPen(colours.color(ink), 1.6))
            tip = 2.5 if chosen else -2.5  # points right to put the panel away, left to bring it out
            x, y = self.width() / 2, 18.0
            painter.drawPolyline(
                [QtCore.QPointF(x - tip, y - 5), QtCore.QPointF(x + tip, y), QtCore.QPointF(x - tip, y + 5)]
            )
            painter.translate(0, self.height())
            painter.rotate(-90)
            text_area = QtCore.QRect(0, 0, self.height() - 28, self.width())
            painter.drawText(text_area, int(QtCore.Qt.AlignmentFlag.AlignCenter), self.text())
        finally:
            painter.end()
        if self.hasFocus():
            draw_focus_line(self, ink=ink)


class FoldingPanel(QtWidgets.QWidget):
    """``content``, a widget of fixed width, docked here or, while ``folded``, behind a tab called ``name``."""

    openChanged = QtCore.Signal(bool)
    contentShown = QtCore.Signal()  # the content came into view, docked or popped out, or went out of it
    focusFreed = QtCore.Signal()  # the content that is about to be put away or moved has the focus: put it elsewhere

    def __init__(self, content: QtWidgets.QWidget, name: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self._content = content
        self._full_width = content.minimumWidth()
        self._folded = self._open = False
        self._in_use = self._was_shown = True
        self._shadow = FloatingShadow(content, FLOATING)
        self.tab = FoldTab(name)
        self.tab.setToolTip(f"Show or hide the {name.lower()}")
        self.tab.clicked.connect(self.set_open)
        self._row = QtWidgets.QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.addWidget(content)
        self._row.addWidget(self.tab, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        self._arrange()

    @property
    def folded(self) -> bool:
        return self._folded

    @property
    def popped_out(self) -> bool:
        """Is the content floating over the window now?"""
        return self._folded and self._open and self._in_use

    @property
    def content_shown(self) -> bool:
        """Is the content in view, docked or popped out?"""
        return self._in_use and (self._open or not self._folded)

    @property
    def width_saved(self) -> int:
        """How much narrower the panel is when it is folded."""
        return self._full_width - TAB_WIDTH

    def set_folded(self, folded: bool) -> None:
        """Docking also puts the pop-out away, so the content floats only after a click on the tab."""
        if folded != self._folded:
            self._folded = folded
            was_open, self._open = self._open, False
            self._arrange()
            if was_open:
                self.openChanged.emit(False)

    def set_open(self, shown: bool) -> None:
        """Pop the content out, or put it away (it is always shown while docked)."""
        if shown != self._open:
            self._open = shown
            self._arrange()
            self.openChanged.emit(shown)

    def set_in_use(self, used: bool) -> None:
        """Not in use: neither the content nor the tab is shown, and the panel takes no room."""
        if used != self._in_use:
            self._in_use = used
            self._arrange()

    def _arrange(self) -> None:
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and self._content.isAncestorOf(focused):
            self.focusFreed.emit()  # Qt would hand it to the next button, which then gets the keys meant for the slice
        host = self.parentWidget()
        floating = self._folded and host is not None
        if floating and self._content.parentWidget() is not host:
            self._row.removeWidget(self._content)
            self._content.setParent(host)
        elif not floating and self._content.parentWidget() is not self:
            self._row.insertWidget(0, self._content)
        inside = self._content.layout()
        if inside is not None:
            pad = POPOUT_PAD if floating else 0
            inside.setContentsMargins(0, pad, 0, pad)
        # the stylesheet gives the pop-out a surface of its own
        self._content.setProperty("popout", "true" if floating else "false")
        self._content.style().unpolish(self._content)
        self._content.style().polish(self._content)
        self.tab.setVisible(self._folded and self._in_use)
        self.tab.setChecked(self._open)
        self._content.setVisible(self.content_shown)
        self.setFixedWidth(TAB_WIDTH if self._folded else self._full_width)
        self.setVisible(self._in_use)
        self._place()
        if self.content_shown != self._was_shown:
            self._was_shown = self.content_shown
            self.contentShown.emit()

    def _place(self) -> None:
        host = self.parentWidget()
        if self._folded and host is not None:
            here = self.geometry()
            self._content.setGeometry(here.left() - self._full_width - 8, here.top(), self._full_width, here.height())
            self._content.raise_()
        if self._folded or self._shadow.isVisible():
            self._shadow.follow(shown=self.popped_out)

    @override
    def moveEvent(self, event: QtGui.QMoveEvent) -> None:
        super().moveEvent(event)
        self._place()

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._place()
