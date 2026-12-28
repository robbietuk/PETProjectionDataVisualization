# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: documents that the operating system asks the running app to open."""

from __future__ import annotations

from typing import cast

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import ViewerViewModel
from ._compat import override
from .application_filter import install_application_filter
from .components import soon


class FileOpenHandler(QtCore.QObject):
    """Loads files that macOS hands to the running app (Dock-icon drop, Finder "Open With", double-click
    on a document). Qt delivers those as ``QFileOpenEvent`` on the application object, also for the
    document that launched the app, which arrives just after ``exec()`` starts.

    Several documents dropped at once arrive as one event each; they are collected and handed to the view
    model together, from a 0 ms timer."""

    def __init__(self, vm: ViewerViewModel, window: QtWidgets.QWidget, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._vm, self._window = vm, window
        self._pending: list[str] = []

    @override
    def eventFilter(self, obj: QtCore.QObject, event: QtCore.QEvent) -> bool:
        # An application-wide filter sees every event of every object: get out cheaply unless this is
        # a file-open event for the application itself.
        if obj is not QtCore.QCoreApplication.instance() or event.type() != QtCore.QEvent.Type.FileOpen:
            return False
        file_event = cast(QtGui.QFileOpenEvent, event)  # what a FileOpen event is
        url = file_event.url()
        path = file_event.file() or (url.toLocalFile() if url.isLocalFile() else "")
        if path:
            if not self._pending:
                soon(self, self._load_pending)
            self._pending.append(path)
        else:
            self._vm.refuse_remote_document(url.toDisplayString())
            self._show_window()
        return True

    def _load_pending(self) -> None:
        paths = self._pending.copy()
        self._pending.clear()  # first: an event that arrives while the file loads belongs to the next batch
        self._vm.open_documents(paths)  # failures are shown in the window's error banner
        self._show_window()

    def _show_window(self) -> None:
        self._window.show()
        self._window.raise_()
        self._window.activateWindow()


def install_file_open_handler(
    app: QtWidgets.QApplication, vm: ViewerViewModel, window: QtWidgets.QWidget
) -> FileOpenHandler:
    # parented to the application, so the handler lives exactly as long as the application does
    handler = FileOpenHandler(vm, window, parent=app)
    install_application_filter(app, handler)
    return handler
