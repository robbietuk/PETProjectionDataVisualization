# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Composition root: the one place that wires model, sources, STIR interface, view model and view."""

from __future__ import annotations

import gc
import logging
import os
import sys
import warnings
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import cast

import shiboken6
from PySide6 import QtCore, QtGui, QtWidgets

from ._refcount_guard import protect_singletons
from .model.dataset import DEFAULT_CACHE_BYTES
from .sources import make_demo_source
from .sources.loader import make_source
from .stir_interface import probe_stir
from .stir_interface.stir_config import (
    CONFIG_DIR_ENV_VAR,
    NO_CONFIG_DIR,
    StirSetupActions,
    config_dir,
    expand_home,
    is_frozen,
)
from .view._compat import override
from .view.components import soon
from .view.styling import apply_theme
from .view.theme import DEFAULT_PALETTE, PALETTES
from .view.window import ViewerWindow, saved_theme
from .viewmodel import ViewerViewModel

SETTINGS_ORGANISATION = "PETProjectionDataVisualization"
SETTINGS_APPLICATION = "viewer"
LOG_FILE_NAME = "viewer.log"  # what a short message on screen leaves out
_MAX_LOG_BYTES = 1_000_000


def open_settings() -> QtCore.QSettings:
    """Where the viewer remembers its settings between sessions: an INI file in the user's configuration
    folder (e.g. ``~/.config/PETProjectionDataVisualization/viewer.ini`` on Linux), or in
    ``$PET_PDV_CONFIG_DIR``, next to the saved STIR path."""
    folder = config_dir() if os.environ.get(CONFIG_DIR_ENV_VAR) else None
    if folder is not None:
        return QtCore.QSettings(str(folder / f"{SETTINGS_APPLICATION}.ini"), QtCore.QSettings.Format.IniFormat)
    return QtCore.QSettings(
        QtCore.QSettings.Format.IniFormat, QtCore.QSettings.Scope.UserScope, SETTINGS_ORGANISATION, SETTINGS_APPLICATION
    )


def build(
    stir_path: str | os.PathLike[str] | None = None,
    theme: str = DEFAULT_PALETTE.name,
    settings: QtCore.QSettings | None = None,
    restart_on_save: bool = False,
    cache_bytes: int | None = DEFAULT_CACHE_BYTES,
    log_path: str = "",
) -> tuple[ViewerViewModel, ViewerWindow]:
    """Create the view model (with the real loader, demo data and STIR setup window) and its window. With
    ``settings`` the window restores the last session's settings and saves its own when it closes.

    ``restart_on_save``: after the STIR setup window saves a path that needs the library path (Linux, macOS),
    restart the viewer so it takes effect. Only for a viewer started from the command line: a restart would end the
    Python session that called ``launch``."""
    protect_singletons()  # also here for callers that build their own window (idempotent)
    # with settings, a restarted viewer finds the theme in use there; it may have changed since the start
    stir_setup = StirSetupActions(
        cli_path=None if stir_path is None else os.fspath(stir_path),
        theme=theme if settings is None else None,
        restartable=restart_on_save,
        cache_mib=None if cache_bytes is None else cache_bytes >> 20,
    )
    vm = ViewerViewModel(
        source_factory=lambda obj: make_source(obj, stir_setup.stir_path),
        demo_factory=make_demo_source,
        stir_probe=lambda: probe_stir(stir_setup.stir_path),
        stir_setup=None if is_frozen() else stir_setup,  # the packaged app has its own STIR
        cache_bytes=cache_bytes,
        log_path=log_path,
        expand_home=expand_home,
    )
    return vm, ViewerWindow(vm, PALETTES[theme], settings)


def start_log(folder: Path | None) -> Path | None:
    """Write the package's log messages to a file in ``folder`` from now on, and return its path. None, with
    a warning, if there is no folder or the file cannot be written: the viewer works without it."""
    logger = logging.getLogger(__package__)
    for handler in logger.handlers[:]:
        if isinstance(handler, RotatingFileHandler):  # an earlier ``launch`` of this Python session
            logger.removeHandler(handler)
            handler.close()
    if folder is None:
        warnings.warn(f"cannot write a log file: {NO_CONFIG_DIR}", RuntimeWarning, stacklevel=2)
        return None
    path = folder / LOG_FILE_NAME
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path, maxBytes=_MAX_LOG_BYTES, backupCount=1, encoding="utf-8", errors="backslashreplace"
        )
    except OSError as exc:
        warnings.warn(f"cannot write the log file {path}: {exc}", RuntimeWarning, stacklevel=2)
        return None
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    return path


class FileOpenHandler(QtCore.QObject):
    """Loads files that macOS hands to the running app (Dock-icon drop, Finder "Open With", double-click
    on a document). Qt delivers those as ``QFileOpenEvent`` on the application object, also for the
    document that launched the app, which arrives just after ``exec()`` starts.

    Several documents dropped at once arrive as one event each; only the last one is loaded, from a
    0 ms timer, so the viewer does not read every file in turn."""

    def __init__(self, vm: ViewerViewModel, window: QtWidgets.QWidget, parent: QtCore.QObject | None = None) -> None:
        super().__init__(parent)
        self._vm, self._window = vm, window
        self._pending: str | None = None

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
            if self._pending is None:
                soon(self, self._load_pending)
            self._pending = path
        else:
            self._vm.report_error(
                f"Cannot open {url.toDisplayString() or 'the document'}: only local files are supported"
            )
            self._show_window()
        return True

    def _load_pending(self) -> None:
        path, self._pending = self._pending, None
        if path:
            self._vm.load(path)  # failures are shown in the window's error banner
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
    app.installEventFilter(handler)
    return handler


def _destroy(obj: QtCore.QObject) -> None:
    """Delete a Qt object and its children now, and no other object that waits for its deletion."""
    if shiboken6.isValid(obj):  # else the caller's program has deleted it
        obj.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(obj, QtCore.QEvent.Type.DeferredDelete)
    # PySide6 before 6.8 lets go of the slots of deleted objects only when the next signal is connected
    other = QtCore.QObject()
    other.destroyed.connect(lambda: None)


def _run_until_closed(app: QtWidgets.QApplication, window: ViewerWindow) -> int:
    """Handle events until ``window`` is closed (or deleted), whatever other windows the caller has open; the
    exit code."""
    thread = QtCore.QThread.currentThread()
    nested = thread.loopLevel() > 0
    loop = QtCore.QEventLoop()

    def leave() -> None:
        if nested:
            loop.quit()
        elif thread.loopLevel() > 0:  # an exit() after the loop has ended would end the caller's next one
            app.exit(0)

    window.closed.connect(leave)
    window.destroyed.connect(leave)
    del window  # Python may keep this frame, with the last unhandled error of the session
    # called from the caller's running event loop (e.g. a button of their program), app.exec() would return at
    # once; without one it is needed, because app.quit() does nothing outside it
    return loop.exec() if nested else app.exec()


def _show_viewer(
    app: QtWidgets.QApplication, vm: ViewerViewModel, window: ViewerWindow, projdata: object, demo: bool
) -> int:
    """Load, show the window until it is closed, then destroy it. Closing only hides a window, and its signal
    connections hold references that Python's garbage collector cannot see, so without this the window, the
    data cache and the open file would stay until Python ends."""
    # only macOS sends QFileOpenEvent
    handler = install_file_open_handler(app, vm, window) if sys.platform == "darwin" else None
    try:
        if demo:
            vm.load_demo()
        elif projdata is not None:
            vm.load(projdata)
        window.show()
        return _run_until_closed(app, window)
    finally:
        if handler is not None:
            app.removeEventFilter(handler)
            _destroy(handler)
        _destroy(window)
        del vm, window, handler  # Python may keep this frame, with the last unhandled error of the session


def launch(
    projdata: object = None,
    stir_path: str | os.PathLike[str] | None = None,
    demo: bool = False,
    theme: str | None = None,
    restart_on_save: bool = False,
    cache_bytes: int | None = DEFAULT_CACHE_BYTES,
) -> int:
    """Open the viewer. ``projdata`` may be a path, a ``stir.ProjData`` or a ``ProjDataSource``. ``theme``
    None uses the theme of the last session (dark the first time). ``cache_bytes`` bounds the memory used
    to cache segments (None: unlimited).

    Blocks until the window is closed, also when the caller's Qt event loop is already running; returns the Qt
    exit code. The window, its cache and the open file are then freed. A load failure is shown in the window.
    Closing it also ends event loops started meanwhile, such as an open dialog of the caller. If the caller's event
    loop was already running, it waits for those instead: of several viewers, the last one opened returns, and is
    freed, first.
    ``restart_on_save`` is for the command line, see ``build``.
    """
    protect_singletons()  # Python 3.11 + PySide6 6.12 would otherwise abort mid-session (see the module)
    # an existing instance is the GUI application of the caller (e.g. an IPython Qt event loop)
    app = cast(QtWidgets.QApplication, QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1]))
    settings = open_settings()
    theme = theme or saved_theme(settings) or DEFAULT_PALETTE.name
    if theme not in PALETTES:
        raise ValueError(f"unknown theme {theme!r}; choose from {sorted(PALETTES)}")
    apply_theme(app, PALETTES[theme])
    log_path = start_log(config_dir())
    try:
        # passed on without a name here: it would keep them alive until after the collection below
        return _show_viewer(
            app,
            *build(stir_path, theme, settings, restart_on_save, cache_bytes, str(log_path or "")),
            projdata,
            demo,
        )
    finally:
        gc.collect()  # the view model and the window refer to each other; do not keep the cache until some later run


launch_GUI = launch  # name of the entry point of the old PyQt5 tool (stir.projdata_visualisation.launch_GUI)
