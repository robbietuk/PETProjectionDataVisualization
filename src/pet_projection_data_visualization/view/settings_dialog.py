# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the Settings window. Every choice applies at once, and the viewer stays usable beside it. The window
that opens it owns the theme, so that choice is only passed on."""

from __future__ import annotations

from PySide6 import QtCore, QtWidgets

from ..viewmodel import COLORMAP_OPTIONS, SLICE_MODE_OPTIONS, THEME_OPTIONS, BindingRegistry, ViewerViewModel
from .components import ChoiceCombo, LabeledRow, PrimaryButton, SegmentedControl, Switch, section_label, wait_cursor
from .label_text import hint
from .theme import DEFAULT_PALETTE


class SettingsDialog(QtWidgets.QDialog):
    theme_chosen = QtCore.Signal(str)

    def __init__(self, vm: ViewerViewModel, theme: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(440)
        self._vm = vm
        self._layout = QtWidgets.QVBoxLayout(self)
        self._layout.setSpacing(10)
        self._add_opening()
        self._add_colours()
        self._add_memory()
        self._add_buttons()
        self._bind()
        self.show_theme(theme)

    def _add_opening(self) -> None:
        self._layout.addWidget(section_label("Opening data"))
        self.reopen = Switch("Reopen the last data")
        self.reopen.setToolTip(hint("Start with the data that was open when the viewer was closed, at the same place"))
        self.reopen.toggled.connect(self._vm.set_reopen_at_start)
        self._layout.addWidget(self.reopen)
        self.first_image = SegmentedControl(SLICE_MODE_OPTIONS)
        self.first_image.setAccessibleName("Image that a file opens with")
        self.first_image.setToolTip(hint("For files opened from now on. Reopened data comes back as you left it"))
        self.first_image.choiceChanged.connect(self._vm.pane.set_first_image)
        self._layout.addWidget(LabeledRow("Open with", self.first_image))
        self.clear_button = QtWidgets.QPushButton("Clear recent files")
        self.clear_button.clicked.connect(lambda: self._vm.clear_recent_files())
        self._layout.addWidget(self.clear_button)

    def _add_colours(self) -> None:
        self._layout.addWidget(section_label("Colours"))
        self.theme = SegmentedControl(THEME_OPTIONS)
        self.theme.setAccessibleName("Theme")
        self.theme.choiceChanged.connect(self._on_theme)
        self._layout.addWidget(LabeledRow("Theme", self.theme))
        self.colormap = ChoiceCombo(COLORMAP_OPTIONS)
        self.colormap.choiceChanged.connect(self._vm.pane.set_colormap)
        self._layout.addWidget(LabeledRow("Colour map", self.colormap))
        self.reverse = Switch("Reverse colours")
        self.reverse.setToolTip(hint("Run the colour map the other way: grey then shows high counts dark on white"))
        self.reverse.toggled.connect(self._vm.pane.set_reverse_colours)
        self._layout.addWidget(self.reverse)

    def _add_memory(self) -> None:
        self._layout.addWidget(section_label("Memory"))
        self.cache = ChoiceCombo(self._vm.cache_options)
        self.cache.choiceChanged.connect(self._vm.set_cache_bytes)
        self._layout.addWidget(LabeledRow("Cache size", self.cache))
        explanation = QtWidgets.QLabel(
            "What has been read stays in memory up to this size, so that going back to it is fast. What is on screen "
            "always stays, even if it is larger."
        )
        explanation.setObjectName("Muted")
        explanation.setWordWrap(True)
        self._layout.addWidget(explanation)

    def _add_buttons(self) -> None:
        self._layout.addStretch(1)
        buttons = QtWidgets.QDialogButtonBox()
        self.defaults_button = buttons.addButton("Restore defaults", QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
        self.defaults_button.setToolTip(
            hint("All choices here and in the panels on the left, as in a new installation. Recent files stay")
        )
        self.defaults_button.clicked.connect(self._restore_defaults)
        self.close_button = PrimaryButton("Close")
        buttons.addButton(self.close_button, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.close_button.clicked.connect(self.accept)
        self._layout.addWidget(buttons)
        self.close_button.setDefault(True)  # only a button already in the window can be it

    def _bind(self) -> None:
        vm, pane = self._vm, self._vm.pane
        window_bindings, pane_bindings = BindingRegistry(vm), BindingRegistry(pane)
        window_bindings.bind("reopen_at_start", lambda: self.reopen.show_checked(vm.reopen_at_start))
        window_bindings.bind("recent_files", lambda: self.clear_button.setEnabled(bool(vm.recent_files)))
        window_bindings.bind("cache_bytes", lambda: self.cache.set_choice(vm.cache_bytes))
        pane_bindings.bind("first_image", lambda: self.first_image.set_choice(pane.first_image))
        pane_bindings.bind("colormap", lambda: self.colormap.set_choice(pane.colormap))
        pane_bindings.bind("reverse_colours", lambda: self.reverse.show_checked(pane.reverse_colours))
        for bindings in (window_bindings, pane_bindings):
            bindings.start()
            self.finished.connect(bindings.stop)

    def _on_theme(self, name: str) -> None:
        self.theme_chosen.emit(name)

    def _restore_defaults(self) -> None:
        with wait_cursor():
            self._vm.restore_defaults()
        self.theme_chosen.emit(DEFAULT_PALETTE.name)

    def show_theme(self, name: str) -> None:
        """The theme was chosen, here or elsewhere."""
        self.theme.set_choice(name)
