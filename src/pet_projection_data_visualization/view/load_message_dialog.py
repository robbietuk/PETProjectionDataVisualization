# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: the pop-up about a file that did not open, or may be shown wrongly. It shows the
``LoadMessage`` it is given; the explanation is in the log."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import LoadMessage
from .components import PrimaryButton
from .label_text import as_plain_text


class LoadMessageDialog(QtWidgets.QDialog):
    def __init__(self, message: LoadMessage, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(message.text)
        self.setMinimumWidth(460)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(12)
        self.heading = QtWidgets.QLabel(message.text)
        self.heading.setObjectName("EmptyTitle")
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.detail = QtWidgets.QLabel(message.detail)
        self.detail.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.detail.setWordWrap(True)
        self.detail.setVisible(bool(message.detail))
        layout.addWidget(self.detail)
        self.path_box = QtWidgets.QLineEdit(message.path)
        self.path_box.setReadOnly(True)
        self.path_box.setAccessibleName("Path of the file")
        self.path_box.setToolTip(as_plain_text(message.path))
        layout.addWidget(self.path_box)
        buttons = QtWidgets.QDialogButtonBox()
        self.log_button = buttons.addButton("Open log", QtWidgets.QDialogButtonBox.ButtonRole.ActionRole)
        self.log_button.setToolTip(as_plain_text(message.log_path))
        self.log_button.setVisible(bool(message.log_path))
        url = QtCore.QUrl.fromLocalFile(message.log_path)
        self.log_button.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(url))
        self.ok_button = PrimaryButton("OK")
        buttons.addButton(self.ok_button, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        self.ok_button.clicked.connect(self.accept)
        layout.addWidget(buttons)
        self.ok_button.setDefault(True)  # not Open log; only a button already in the window can be it
        self.ok_button.setFocus()  # not the path, which would then be shown selected
