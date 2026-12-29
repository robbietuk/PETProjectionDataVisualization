# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the panel that drops down from the update icon. It floats over the window's content and blocks
nothing: a click elsewhere puts it away, and still does what it does."""

from __future__ import annotations

from typing import cast

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import BindingRegistry, UpdateStep, UpdatesViewModel
from . import components as ui
from ._compat import override
from .application_filter import install_application_filter
from .elevation import FloatingShadow
from .theme import FLOATING

WIDTH = 400
GAP = 6  # under the icon


class _PressWatcher(QtCore.QObject):
    """Application-wide event filter, installed only while the panel is open."""

    pressed = QtCore.Signal(QtCore.QPoint)

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.MouseButtonPress and isinstance(watched, QtWidgets.QWidget):
            self.pressed.emit(cast(QtGui.QMouseEvent, event).globalPosition().toPoint())
        return False


class UpdatePanel(QtWidgets.QFrame):
    """Shown while ``updates.panel_open``. ``icon`` is the button it hangs from."""

    def __init__(self, updates: UpdatesViewModel, icon: QtWidgets.QWidget, window: QtWidgets.QWidget) -> None:
        super().__init__(window)
        self._updates = updates
        self._icon = icon
        self.setObjectName("UpdatePanel")
        self.setAccessibleName("Update")
        self.setFixedWidth(WIDTH)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)
        self.heading = QtWidgets.QLabel("")
        self.heading.setObjectName("PanelTitle")
        layout.addWidget(self.heading)
        self.parts = QtWidgets.QWidget()  # what the update consists of
        self.parts.setObjectName("Parts")
        grid = QtWidgets.QGridLayout(self.parts)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setColumnStretch(1, 1)
        self.viewer_line, self.libraries_line, self.stir_line = (QtWidgets.QLabel("") for _ in range(3))
        lines = (("Viewer", self.viewer_line), ("Libraries", self.libraries_line), ("STIR", self.stir_line))
        for row_number, (name, line) in enumerate(lines):
            caption = QtWidgets.QLabel(name)
            caption.setObjectName("Muted")
            grid.addWidget(caption, row_number, 0)
            grid.addWidget(line, row_number, 1)
        layout.addWidget(self.parts)
        self.message = QtWidgets.QLabel("")
        self.message.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setAccessibleName("Download")
        layout.addWidget(self.progress)
        self.page_button = QtWidgets.QPushButton("What's new")
        self.page_button.setToolTip(updates.page)
        self.page_button.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(updates.page)))
        self.later_button = QtWidgets.QPushButton("Remind me later")
        self.later_button.clicked.connect(lambda: updates.close_panel())
        self.cancel_button = QtWidgets.QPushButton("Cancel download")
        self.cancel_button.clicked.connect(lambda: updates.cancel_download())
        self.download_button = ui.PrimaryButton("Download")
        self.download_button.clicked.connect(lambda: updates.download())
        self.install_button = ui.PrimaryButton("Install now")
        self.install_button.clicked.connect(lambda: updates.install())
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.page_button)
        row.addStretch(1)
        for button in (self.cancel_button, self.later_button, self.download_button, self.install_button):
            row.addWidget(button)
        layout.addLayout(row)
        self._shadow = FloatingShadow(self, FLOATING)
        self._watcher = _PressWatcher(self)
        self._watcher.pressed.connect(self._on_press)
        self._watching = False
        self.setVisible(False)
        window.installEventFilter(self)  # to follow its size
        self.bindings = BindingRegistry(updates)
        self.bindings.bind("message", self._paint_message)
        self.bindings.bind("percent", lambda: self.progress.setValue(updates.percent))
        self.bindings.bind(("step", "available", "size", "whole"), self._paint_step)
        self.bindings.bind("panel_open", lambda: self.setVisible(updates.panel_open))

    def _paint_message(self) -> None:
        self.message.setText(self._updates.message)
        self._place()

    def _paint_step(self) -> None:
        updates = self._updates
        step = updates.step
        loading = step is UpdateStep.DOWNLOAD
        self.heading.setText(updates.title)
        self.viewer_line.setText(updates.viewer_text)
        self.libraries_line.setText(updates.libraries_text)
        self.stir_line.setText(updates.stir_text)
        self.parts.setVisible(updates.can_install)
        self.progress.setVisible(loading)
        self.cancel_button.setVisible(loading)
        self.page_button.setText("What's new" if updates.can_install else "Open download page")
        self.page_button.setToolTip(updates.page)
        self.later_button.setVisible(not loading)
        self.later_button.setEnabled(step is not UpdateStep.CLOSE)
        self.download_button.setVisible(step is UpdateStep.OFFER and updates.can_install)
        self.install_button.setVisible(step in (UpdateStep.READY, UpdateStep.CLOSE))
        self.install_button.setEnabled(step is UpdateStep.READY)
        self._place()

    def _place(self) -> None:
        """Under the icon, and inside the window."""
        window = self.window()
        if self.isHidden():
            return
        layout = self.layout()
        height = layout.heightForWidth(WIDTH) if layout is not None else self.sizeHint().height()
        self.setFixedHeight(height)
        corner = self._icon.mapTo(window, QtCore.QPoint(self._icon.width(), self._icon.height() + GAP))
        self.move(max(0, min(corner.x(), window.width()) - WIDTH), corner.y())
        self.raise_()
        self._shadow.follow()

    def _on_press(self, at: QtCore.QPoint) -> None:
        """A press elsewhere in this window puts the panel away. Not one on the icon, which does so itself."""
        pressed = QtWidgets.QApplication.widgetAt(at)
        if pressed is not None and pressed.window() is not self.window():
            return  # another window's
        if not any(w.rect().contains(w.mapFromGlobal(at)) for w in (self, self._icon)):
            self._updates.close_panel()

    def _watch(self, on: bool) -> None:
        app = QtWidgets.QApplication.instance()
        if app is None or on == self._watching:
            return
        if on:
            install_application_filter(app, self._watcher)
        else:
            app.removeEventFilter(self._watcher)
        self._watching = on

    @override
    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._watch(True)
        self._place()

    @override
    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        # also when the window is hidden: the filter must not outlive its widgets while they are torn down
        self._watch(False)
        self._shadow.follow(shown=False)
        super().hideEvent(event)

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() in (QtCore.QEvent.Type.Resize, QtCore.QEvent.Type.LayoutRequest):
            self._place()
        return False
