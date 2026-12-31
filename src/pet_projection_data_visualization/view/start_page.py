# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the page shown before any data is open."""

from __future__ import annotations

from collections.abc import Callable

from PySide6 import QtCore

from ..viewmodel import BindingRegistry, ViewerViewModel
from .components import EmptyState
from .label_text import breakable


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
