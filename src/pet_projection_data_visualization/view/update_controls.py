# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the window's controls for updates: the icon in the top bar with its panel, and the section in
*Settings*. All are bound to an ``UpdatesViewModel``."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..viewmodel import REMIND_AFTER_MS, BindingRegistry, UpdateStep, UpdatesViewModel
from . import components as ui
from .label_text import hint
from .theme import Palette
from .update_icon import IconLook, UpdateIcon
from .update_panel import UpdatePanel

KEY_UPDATES = "updates/state"  # in the QSettings: UpdatesViewModel.settings_text_to_save()
_LOOKS = {UpdateStep.OFFER: IconLook.OFFER, UpdateStep.DOWNLOAD: IconLook.PROGRESS}


class UpdateControls(QtCore.QObject):
    restarting = QtCore.Signal()  # the window is about to close, and the new version to start
    focusFreed = QtCore.Signal()  # the panel closed with the focus in it: put it elsewhere

    def __init__(self, updates: UpdatesViewModel, window: QtWidgets.QWidget, palette: Palette) -> None:
        super().__init__(window)
        self._updates = updates
        self._window = window
        self.icon = UpdateIcon(palette)
        self.icon.clicked.connect(lambda: updates.toggle_panel())
        self.icon.setVisible(False)
        self.panel = UpdatePanel(updates, self.icon, window)
        self.status = QtWidgets.QLabel("")
        self.check_button = QtWidgets.QPushButton("Check for a new version")
        self.start_switch = ui.Switch("Check at every start")
        self._remind_timer = QtCore.QTimer(self)
        self._remind_timer.setSingleShot(True)
        self._remind_timer.timeout.connect(lambda: updates.remind())
        self.bindings = BindingRegistry(updates)
        self.bindings.bind("available", self._on_available)
        self.bindings.bind(("step", "percent"), self._paint_icon)
        self.bindings.bind("panel_open", self._on_panel_open)
        self.bindings.bind("step", self._on_step)

    def start(self) -> None:
        self.bindings.start()
        self.panel.bindings.start()

    def set_palette(self, palette: Palette) -> None:
        self.icon.set_palette(palette)

    def add_section(self, layout: QtWidgets.QVBoxLayout) -> None:
        """The *Version* section of the Settings flyout, if there is a way to check."""
        updates = self._updates
        if not updates.can_check:
            return
        layout.addWidget(ui.section_label("Version"))
        self.status.setObjectName("Muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.check_button.setToolTip(hint("Ask GitHub for the newest version. Nothing about you or your data is sent"))
        self.check_button.clicked.connect(lambda: updates.check())
        layout.addWidget(self.check_button)
        self.start_switch.toggled.connect(self._on_start_switch)
        self.start_switch.setVisible(updates.installed_app)  # only that one checks by itself
        layout.addWidget(self.start_switch)
        self.bindings.bind("status", lambda: self.status.setText(updates.status))
        self.bindings.bind("checking", lambda: self.check_button.setEnabled(not updates.checking))
        self.bindings.bind(
            "check_at_start",
            lambda: ui.silently(self.start_switch, lambda: self.start_switch.setChecked(updates.check_at_start)),
        )

    def restore(self, settings: QtCore.QSettings) -> None:
        self._updates.restore_settings_text(self._stored(settings))

    def save(self, settings: QtCore.QSettings) -> None:
        settings.setValue(KEY_UPDATES, self._updates.settings_text_to_save(self._stored(settings)))

    @staticmethod
    def _stored(settings: QtCore.QSettings) -> str:
        text = settings.value(KEY_UPDATES)
        return text if isinstance(text, str) else ""

    def close_panel(self) -> bool:
        """Esc: close the panel. Returns whether it was open."""
        was_open = self._updates.panel_open
        self._updates.close_panel()
        return was_open

    def _on_start_switch(self, on: bool) -> None:
        self._updates.set_check_at_start(on)

    def _on_available(self) -> None:
        self.icon.setVisible(self._updates.available)
        if self._updates.available:
            self._remind_timer.start(REMIND_AFTER_MS)
        else:
            self._remind_timer.stop()

    def _on_panel_open(self) -> None:
        focus = self._window.focusWidget()
        if not self._updates.panel_open and focus is not None and self.panel.isAncestorOf(focus):
            self.focusFreed.emit()

    def _paint_icon(self) -> None:
        updates = self._updates
        self.icon.show_state(_LOOKS.get(updates.step, IconLook.READY), updates.percent, updates.icon_text)

    def _on_step(self) -> None:
        if self._updates.step is UpdateStep.CLOSE:
            self.restarting.emit()
            ui.soon(self._window, self._window.close)  # the installer waits for the end of the program
