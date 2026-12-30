# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: opens the last session's data again, and saves what is open when the window closes.

Only for a viewer started from the command line or as an app: ``launch`` leaves out the data of the program that
calls it. While the data is being opened, a mark in the settings file says so. A start that finds one knows that
the last viewer ended meanwhile (a crash in a library, or a user who gave up on a drive that does not answer), and
only offers to open it."""

from __future__ import annotations

from PySide6 import QtCore

from ..viewmodel import BindingRegistry, ViewerViewModel
from ._compat import override
from .components import soon, wait_cursor
from .window import ViewerWindow

# QSettings keys
KEY_SESSION = "viewer/session"  # ViewerViewModel.session_text_to_save()
KEY_OPENING = "viewer/session_opening"  # there while the last session's data is being opened
SETTLED_MS = 1000  # from the data on screen to the end of the mark: drawing it may end the viewer too


class SessionKeeper(QtCore.QObject):
    """Belongs to ``window``, and is deleted with it."""

    def __init__(self, vm: ViewerViewModel, window: ViewerWindow, settings: QtCore.QSettings) -> None:
        super().__init__(window)
        self._vm, self._window, self._settings = vm, window, settings
        self._settled = QtCore.QTimer(self)
        self._settled.setSingleShot(True)
        self._settled.timeout.connect(self._remove_mark)
        self._bindings = BindingRegistry(vm)
        self._bindings.bind("reopened_camera", self._turn_scanner)
        self._bindings.start()
        window.empty.reopen_requested.connect(self._reopen_as_asked)
        window.settings_saved.connect(self._save)
        window.updates.restarting.connect(self._reopen_after_restart)

    def reopen(self) -> None:
        """Open the last session's data, unless the user switched that off or it ended the viewer the last time. The
        window comes first, saying what it opens: a slow drive must not look like a viewer that does not start."""
        if self._vm.find_last_session(self._stored(), self._settings.contains(KEY_OPENING)):
            self._window.empty.installEventFilter(self)

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.Paint:
            watched.removeEventFilter(self)
            soon(self, self._reopen_by_itself)  # after this paint
        return False

    def _reopen_by_itself(self) -> None:
        if self._window.isVisible() and not self._vm.loaded:  # else closed, or a document was opened meanwhile
            self._reopen(by_itself=True)

    def _reopen_as_asked(self) -> None:
        self._reopen(by_itself=False)

    def _reopen_after_restart(self) -> None:
        self._vm.reopen_after_restart()

    def _reopen(self, by_itself: bool) -> None:
        self._settings.setValue(KEY_OPENING, True)
        self._settings.sync()  # on the disk before anything can go wrong
        with wait_cursor():
            opened = self._vm.reopen_last_session(by_itself)
        if opened:
            self._settled.start(SETTLED_MS)
        else:
            self._remove_mark()

    def _remove_mark(self) -> None:
        self._settled.stop()
        self._settings.remove(KEY_OPENING)
        self._settings.sync()

    def _stored(self) -> str:
        stored = self._settings.value(KEY_SESSION)
        return stored if isinstance(stored, str) else ""

    def _save(self) -> None:
        self._settings.sync()  # another viewer may have saved its own
        text = self._vm.session_text_to_save(self._stored(), self._window.pane.scanner_view.camera)
        self._settings.setValue(KEY_SESSION, text)
        if self._vm.loaded:  # else the mark, if there is one, is about data that was not opened since
            self._remove_mark()
        self._settings.sync()

    def _turn_scanner(self) -> None:
        if self._vm.reopened_camera is not None:
            self._window.pane.scanner_view.set_camera(self._vm.reopened_camera)
