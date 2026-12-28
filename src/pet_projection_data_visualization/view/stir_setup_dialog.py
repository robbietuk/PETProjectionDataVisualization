# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: the STIR setup window, bound to a ``StirSetupViewModel``.

Shown by the main window when a STIR file is opened and ``stir`` cannot be imported. It only forwards
input to the view model and shows its state; testing, saving and restarting happen behind it.
"""

from __future__ import annotations

import html
from collections.abc import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import BindingRegistry, StirSetupViewModel
from ._compat import override
from .components import CopyableLabel, PrimaryButton, silently
from .label_text import breakable

_POLL_MS = 50  # how often a running test is asked for its result


class StirSetupDialog(QtWidgets.QDialog):
    def __init__(self, setup: StirSetupViewModel, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setup = setup
        self.setWindowTitle("Set up STIR")
        self.setModal(True)
        self.setMinimumWidth(560)
        layout = self._layout = QtWidgets.QVBoxLayout(self)

        self.heading = QtWidgets.QLabel("Where is STIR installed?")
        self.heading.setObjectName("EmptyTitle")
        layout.addWidget(self.heading)

        self.explanation = QtWidgets.QLabel(breakable(setup.explanation))
        self.explanation.setTextFormat(QtCore.Qt.TextFormat.PlainText)  # it holds a file name
        self.explanation.setWordWrap(True)
        layout.addWidget(self.explanation)

        row = QtWidgets.QHBoxLayout()
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText("Folder where STIR is installed")
        self.path_edit.setAccessibleName("Folder where STIR is installed")
        self.path_edit.textEdited.connect(setup.set_path)
        self.browse_button = QtWidgets.QPushButton("Browse...")
        self.browse_button.clicked.connect(self._browse)
        row.addWidget(self.path_edit, 1)
        row.addWidget(self.browse_button)
        layout.addLayout(row)

        self.how_to = QtWidgets.QLabel(
            "".join(
                f"<p><b>{html.escape(question)}</b><br>{html.escape(answer)}</p>" for question, answer in setup.how_to
            )
        )
        self.how_to.setWordWrap(True)
        self.how_to.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.how_to)

        self.result_label = CopyableLabel()  # it often holds a path
        self.result_label.setObjectName("StirSetupResult")
        layout.addWidget(self.result_label)

        buttons = QtWidgets.QDialogButtonBox()
        self.test_button = buttons.addButton("Test", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.save_button = PrimaryButton("Save and open")
        buttons.addButton(self.save_button, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.cancel_button = buttons.addButton(QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        # clicked, not the box's accepted/rejected: Save closes the window only when it worked
        self.test_button.clicked.connect(lambda: self._start(self.test_button, setup.test))
        self.save_button.clicked.connect(lambda: self._start(self.save_button, setup.save))
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(buttons)
        self.save_button.setDefault(True)  # Enter saves, not Browse; only a button already in the window can be it

        self._focus_after_test: QtWidgets.QPushButton | None = None
        self._poll_timer = QtCore.QTimer(self)
        self._poll_timer.setInterval(_POLL_MS)
        self._poll_timer.timeout.connect(self._poll)
        self.bindings = BindingRegistry(setup)
        self.bindings.bind("path", self._paint_path)
        self.bindings.bind(("testing", "result"), self._paint_result)
        self.bindings.bind(("testing", "saved_path"), self._paint_buttons)
        self.bindings.start()
        self.finished.connect(self._on_finished)

    @override
    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        self._fit_height()

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self._fit_height()

    def _fit_height(self) -> None:
        """Never lower than the wrapped texts need: Qt's own minimum ignores that they wrap."""
        self.setMinimumHeight(self._layout.totalHeightForWidth(self.width()))

    def _on_finished(self, _code: int) -> None:
        self._poll_timer.stop()
        self.bindings.stop()
        self.setup.cancel()

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Choose the STIR folder", self.setup.path)
        if folder:
            self.setup.set_path(folder)

    def _start(self, button: QtWidgets.QPushButton, command: Callable[[], None]) -> None:
        if self.focusWidget() is button:
            # The button is disabled during the test. Qt would give the focus to Cancel, where a second press of
            # Space or Enter would stop the test
            self._focus_after_test = button
            self.result_label.setFocus()
        command()
        self._close_if_saved()

    def _poll(self) -> None:
        self.setup.poll()
        self._close_if_saved()

    def _close_if_saved(self) -> None:
        if self.setup.saved_path is not None:
            self.accept()

    def _paint_buttons(self) -> None:
        testing = self.setup.testing
        self.test_button.setEnabled(not testing)
        self.browse_button.setEnabled(not testing)  # its window would stay open over one that a Save closes
        self.save_button.setEnabled(not testing and self.setup.saved_path is None)
        if testing:
            self._poll_timer.start()
            return
        self._poll_timer.stop()
        button, self._focus_after_test = self._focus_after_test, None
        if button is not None and self.focusWidget() is self.result_label:
            button.setFocus()

    def _paint_path(self) -> None:
        if self.path_edit.text() != self.setup.path:
            silently(self.path_edit, lambda: self.path_edit.setText(self.setup.path))

    def _paint_result(self) -> None:
        if self.setup.testing:
            self.result_label.setText("Testing...")
            return
        result = self.setup.result
        if result is None:
            self.result_label.setText("")
            return
        mark = "\N{CHECK MARK}" if result.ok else "\N{BALLOT X}"
        self.result_label.set_message(f"{mark} {result.message}")
        self._fit_height()
