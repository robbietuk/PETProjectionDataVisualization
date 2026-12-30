# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the page shown before any data is open, and the switch for what a start opens by itself."""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore

from ..viewmodel import BindingRegistry, ViewerViewModel
from .components import EmptyState, Switch, silently
from .label_text import breakable, hint


class StartPage(EmptyState):
    reopen_requested = QtCore.Signal()  # see ``reopening``

    def __init__(self, vm: ViewerViewModel, open_file: Callable[[], None], load_demo: Callable[[], None]) -> None:
        super().__init__("No projection data loaded", vm.start_hint)
        self._vm = vm
        self.hint_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # a file may be called a<b>.hs
        self.reopen_button = self.add_action("Reopen", self.reopen_requested.emit)
        self.add_action("Open file...", open_file, primary=True)
        self.add_action("Load demo data", load_demo)
        self._bindings = BindingRegistry(vm)
        self._bindings.bind("start_hint", self._paint_hint)
        self._bindings.bind("can_reopen", self._paint_reopen)
        self._bindings.start()

    def _paint_hint(self) -> None:
        self.hint_label.setText(breakable(self._vm.start_hint))

    def _paint_reopen(self) -> None:
        self.reopen_button.setVisible(self._vm.can_reopen)


class ReopenSwitch(Switch):
    """Whether a start without a file opens the last data."""

    def __init__(self, vm: ViewerViewModel) -> None:
        super().__init__("Reopen the last data")
        self._vm = vm
        self.setToolTip(hint("Start with the data that was open when the viewer was closed, at the same place"))
        self.toggled.connect(self._choose)
        self._bindings = BindingRegistry(vm)
        self._bindings.bind("reopen_at_start", self._paint)
        self._bindings.start()

    def _choose(self, on: bool) -> None:
        self._vm.set_reopen_at_start(on)

    def _paint(self) -> None:
        silently(self, lambda: self.setChecked(self._vm.reopen_at_start))
