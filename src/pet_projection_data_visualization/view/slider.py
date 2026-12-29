# SPDX-License-Identifier: Apache-2.0
"""The slider of a toolbar row."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override

WIDEST_COMMON_LIMIT = "-000"  # most limits have at most three digits and a sign


class LimitLabel(QtWidgets.QLabel):
    """The lowest or highest value of a slider, beside that end of it. All are equally wide, unless a value needs
    more, so the sliders of the rows line up and one does not move when the limits of its axis change."""

    def __init__(self, side: QtCore.Qt.AlignmentFlag, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Muted")
        self.setAlignment(side | QtCore.Qt.AlignmentFlag.AlignVCenter)

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        hint = super().minimumSizeHint()
        return hint.expandedTo(QtCore.QSize(self.fontMetrics().horizontalAdvance(WIDEST_COMMON_LIMIT), 0))

    @override
    def sizeHint(self) -> QtCore.QSize:
        return self.minimumSizeHint().expandedTo(super().sizeHint())


class JumpSlider(QtWidgets.QSlider):
    """A horizontal slider whose handle jumps to where it is clicked, in one change of the value, and can be dragged
    on from there. Qt's own moves by a page towards the click, and goes on while the button is held."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(QtCore.Qt.Orientation.Horizontal, parent)

    def _part(self, part: QtWidgets.QStyle.SubControl) -> QtCore.QRect:
        option = QtWidgets.QStyleOptionSlider()
        self.initStyleOption(option)
        return self.style().subControlRect(QtWidgets.QStyle.ComplexControl.CC_Slider, option, part, self)

    def _handle(self) -> QtCore.QRect:
        return self._part(QtWidgets.QStyle.SubControl.SC_SliderHandle)

    def _value_at(self, x: int) -> int:
        """The value whose handle is centred nearest to ``x``."""
        option = QtWidgets.QStyleOptionSlider()
        self.initStyleOption(option)
        groove, handle = self._part(QtWidgets.QStyle.SubControl.SC_SliderGroove), self._handle()
        return QtWidgets.QStyle.sliderValueFromPosition(
            self.minimum(),
            self.maximum(),
            x - groove.x() - (handle.center().x() - handle.x()),  # as in the drag that a press on its middle starts
            groove.width() - handle.width(),
            option.upsideDown,
        )

    @override
    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position().toPoint()
        if event.buttons() != QtCore.Qt.MouseButton.LeftButton or self._handle().contains(pos):
            super().mousePressEvent(event)
            return
        self.setValue(self._value_at(pos.x()))
        # Qt now sees a press on the middle of the handle, also where the nearest value is some way from the mouse:
        # it starts a drag that follows the mouse
        middle = QtCore.QPointF(self._handle().center())
        press = QtGui.QMouseEvent(
            event.type(), middle, self.mapToGlobal(middle), event.button(), event.buttons(), event.modifiers()
        )
        super().mousePressEvent(press)
        event.setAccepted(press.isAccepted())
