# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Composition root: the one place that wires model, sources, STIR interface, view model and view."""

from __future__ import annotations

import ctypes
import datetime
import gc
import logging
import os
import signal
import sys
import threading
import warnings
import weakref
from collections.abc import Generator
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import cast

import PySide6
import shiboken6
from PySide6 import QtCore, QtWidgets

from . import __version__
from ._refcount_guard import protect_singletons
from .model.dataset import DEFAULT_CACHE_BYTES
from .model.freed_memory import return_freed_memory
from .sources import make_demo_source
from .sources.loader import make_source
from .stir_interface import probe_stir
from .stir_interface.stir_config import (
    CONFIG_DIR_ENV_VAR,
    NO_CONFIG_DIR,
    StirSetupActions,
    config_dir,
    expand_home,
    finish_restart,
    is_frozen,
)
from .updater.self_update import SelfUpdate
from .updater.update_install import bundled_stir_version
from .view.file_open import install_file_open_handler
from .view.reopening import SessionKeeper
from .view.theme import DEFAULT_PALETTE, PALETTES
from .view.window import ViewerWindow, saved_theme
from .viewmodel import UpdatesViewModel, ViewerViewModel

SETTINGS_ORGANISATION = "PETProjectionDataVisualization"
SETTINGS_APPLICATION = "viewer"
LOG_FILE_NAME = "viewer.log"  # what a short message on screen leaves out
_MAX_LOG_BYTES = 1_000_000
_CTRL_C_CHECK_MS = 100


def open_settings() -> QtCore.QSettings:
    """Where the viewer remembers its settings between sessions: an INI file in the user's configuration
    folder (``~/.config/PETProjectionDataVisualization/viewer.ini`` on Linux, and on macOS too, where Qt does not
    use ``~/Library`` for INI files), or in ``$PET_PDV_CONFIG_DIR``, next to the saved STIR path."""
    folder = config_dir() if os.environ.get(CONFIG_DIR_ENV_VAR) else None
    if folder is not None:
        return QtCore.QSettings(str(folder / f"{SETTINGS_APPLICATION}.ini"), QtCore.QSettings.Format.IniFormat)
    return QtCore.QSettings(
        QtCore.QSettings.Format.IniFormat, QtCore.QSettings.Scope.UserScope, SETTINGS_ORGANISATION, SETTINGS_APPLICATION
    )


def working_folder() -> str:
    """The folder the viewer was started from; "" if it has gone."""
    try:
        return str(Path.cwd())
    # guardlint: ignore[exceptions/no-silent-fallback] it is only where the save dialog could start
    except OSError:
        return ""


def write_file(path: str, data: bytes) -> None:
    """Write ``data`` to ``path``. Raises ``OSError`` with the reason. A file that is there is replaced only once
    everything is written, so that a full disk does not cost it, unless its folder takes no new files."""
    out = QtCore.QSaveFile(path)
    out.setDirectWriteFallback(True)  # write into the file itself where its folder takes no new files
    Mode = QtCore.QIODevice.OpenModeFlag
    if not out.open(Mode.WriteOnly | Mode.Unbuffered):  # a buffer would lose the reason
        raise OSError(out.errorString())
    left = data
    while left:  # on a full disk Qt may write a part and report no error until the next try
        written = out.write(left)
        if written <= 0:
            raise OSError(out.errorString())  # without commit() the old file stays
        left = left[written:]
    if not out.commit():
        raise OSError(out.errorString())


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
    caches = QtCore.QStandardPaths.writableLocation(QtCore.QStandardPaths.StandardLocation.GenericCacheLocation)
    self_update = SelfUpdate(
        Path(sys.executable) if is_frozen() else None, Path(caches) / SETTINGS_ORGANISATION / "update"
    )
    vm = ViewerViewModel(
        source_factory=lambda obj: make_source(obj, stir_setup.stir_path),
        demo_factory=make_demo_source,
        stir_probe=lambda: probe_stir(stir_setup.stir_path),
        stir_setup=None if is_frozen() else stir_setup,  # the packaged app has its own STIR
        cache_bytes=cache_bytes,
        log_path=log_path,
        expand_home=expand_home,
        file_exists=os.path.exists,
        write_file=write_file,
        working_folder=working_folder,
        updates=UpdatesViewModel(
            __version__,
            self_update,
            installed_app=is_frozen(),
            stir_version=bundled_stir_version(Path(sys.executable)) if is_frozen() else "",
            today=lambda: datetime.datetime.now().astimezone().toordinal(),
        ),
    )
    vm.subscribe(_after_load)
    window = ViewerWindow(vm, PALETTES[theme], settings)
    self_update.setParent(window)  # deleted with it
    self_update.remove_old_downloads(__version__)
    return vm, window


def _after_load(changed: frozenset[str]) -> None:
    """Give the memory of the previous data set back, once nothing on screen refers to it any more."""
    # source_path: a load that worked. error: one that did not may have freed the cache first
    if not changed.isdisjoint({"source_path", "error"}):
        QtCore.QTimer.singleShot(0, return_freed_memory)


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


def _destroy(obj: QtCore.QObject) -> None:
    """Delete a Qt object and its children now, and no other object that waits for its deletion."""
    if shiboken6.isValid(obj):  # else the caller's program has deleted it
        obj.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(obj, QtCore.QEvent.Type.DeferredDelete)
    # PySide6 before 6.8 lets go of the slots of deleted objects only when the next signal is connected
    other = QtCore.QObject()
    other.destroyed.connect(lambda: None)


class _UntilClosed:
    """Notices, from now on, when ``window`` is closed or deleted, also before ``run`` waits for it."""

    def __init__(self, app: QtWidgets.QApplication, window: ViewerWindow) -> None:
        self.closed = False
        self._app = app
        self._thread = QtCore.QThread.currentThread()
        self._nested = self._thread.loopLevel() > 0
        self._loop = QtCore.QEventLoop()
        window.closed.connect(self._leave)
        window.destroyed.connect(self._leave)

    def _leave(self) -> None:
        self.closed = True
        if self._nested:
            self._loop.quit()
        elif self._thread.loopLevel() > 0:  # an exit() after the loop has ended would end the caller's next one
            self._app.exit(0)

    def run(self) -> int:
        """Handle events until the window is closed, whatever other windows the caller has open; the exit code."""
        # called from the caller's running event loop (e.g. a button of their program), app.exec() would return at
        # once; without one it is needed, because app.quit() does nothing outside it
        if self._nested:
            return 0 if self.closed else self._loop.exec()
        code = 0 if self.closed else self._app.exec()
        # Qt posts a Quit event when the last window closes. The loop has ended without it, and the caller's next
        # processEvents() would handle it: after that, Qt ends the next QEventLoop, such as that of a dialog, at once.
        QtCore.QCoreApplication.removePostedEvents(self._app, QtCore.QEvent.Type.Quit.value)
        return code


class _CtrlC:
    """What Ctrl-C has done to the viewer of one ``launch``."""

    def __init__(self, window: ViewerWindow) -> None:
        self.window: weakref.ref[ViewerWindow] | None = weakref.ref(window)  # None once Ctrl-C has closed it
        # opened while others wait for a Ctrl-C to close them: that one counts here too
        self.pressed = any(viewer.pressed and viewer.window is not None for viewer in _ctrl_c_viewers)
        self.closing = False  # an interrupt now would leave the window open, or our handler set


_ctrl_c_viewers: list[_CtrlC] = []  # a launch from a running event loop can come while another one waits


def _on_ctrl_c(_signal: int, _frame: object) -> None:
    if any(viewer.closing for viewer in _ctrl_c_viewers):
        return
    if all(viewer.pressed for viewer in _ctrl_c_viewers):  # not closed yet: get out of whatever keeps Python busy
        raise KeyboardInterrupt
    for viewer in _ctrl_c_viewers:
        viewer.pressed = True  # no more here: this runs in the middle of any Python code, such as a paint event


def _close_after_ctrl_c() -> None:
    """Close all windows that wait for it at once: the event loop of the first viewer to close may end the others'."""
    waiting = [viewer for viewer in _ctrl_c_viewers if viewer.pressed and viewer.window is not None]
    for viewer in waiting:
        viewer.closing = True
    for viewer in waiting:
        window = None if viewer.window is None else viewer.window()
        viewer.window = None
        if window is not None and shiboken6.isValid(window):
            window.close()
    for viewer in waiting:
        viewer.closing = False


@contextmanager
def _ctrl_c_closes(window: ViewerWindow) -> Generator[None, None, None]:
    """Close ``window`` at Ctrl-C, and raise the ``KeyboardInterrupt`` once its event loop has ended. Python's own
    handler would raise it in whichever Qt slot runs next, where PySide prints it and goes on. A second Ctrl-C does
    that, to interrupt a slot that does not end. Another handler than Python's own is the caller's, and stays."""
    before = signal.getsignal(signal.SIGINT)
    if before is not signal.default_int_handler and before is not _on_ctrl_c:
        yield
        return
    viewer = _CtrlC(window)
    del window  # Qt may keep a timer's callback for longer
    # Python runs a handler only between two steps of Python code, and Qt waits for events without running any
    timer = QtCore.QTimer()
    timer.timeout.connect(_close_after_ctrl_c)
    timer.start(_CTRL_C_CHECK_MS)
    _ctrl_c_viewers.append(viewer)
    signal.signal(signal.SIGINT, _on_ctrl_c)
    try:
        yield
    finally:
        viewer.closing = True
        timer.stop()
        if signal.getsignal(signal.SIGINT) is _on_ctrl_c:  # else the caller has set another one meanwhile
            signal.signal(signal.SIGINT, before)
        _ctrl_c_viewers.remove(viewer)
    if viewer.pressed:
        raise KeyboardInterrupt


def _show_viewer(
    app: QtWidgets.QApplication,
    vm: ViewerViewModel,
    window: ViewerWindow,
    projdata: object,
    demo: bool,
    start_problem: str | None = None,
    session: QtCore.QSettings | None = None,
) -> int:
    """Load, show the window until it is closed, then destroy it. Closing only hides a window, and its signal
    connections hold references that Python's garbage collector cannot see, so without this the window, the
    data cache and the open file would stay until Python ends. ``session``: where to save what is open, and to
    find what to open when nothing is given."""
    # only macOS sends QFileOpenEvent
    handler = install_file_open_handler(app, vm, window) if sys.platform == "darwin" else None
    try:
        with _ctrl_c_closes(window):  # also while loading, which runs Qt slots too
            until_closed = _UntilClosed(app, window)
            QtCore.QTimer.singleShot(0, window, vm.updates.check_after_start)  # here, while the window surely exists
            if projdata is not None and not demo:
                finish_restart()  # Qt works; a file that ends STIR says nothing about the libraries
            if demo:
                vm.load_demo()
            elif isinstance(projdata, (str, os.PathLike)):
                vm.load_path(os.fspath(projdata))  # as typed on a command line: maybe empty, quoted or with a ~
            elif projdata is not None:
                vm.load(projdata)
            if start_problem is not None:
                vm.report_start_problem(start_problem)
            QtCore.QTimer.singleShot(0, finish_restart)  # once events are handled, and before a file is reopened
            if session is not None:
                keeper = SessionKeeper(vm, window, session)
                if projdata is None and not demo:
                    keeper.reopen()
                del keeper
            if not until_closed.closed:
                window.show()
            return until_closed.run()
    finally:
        if handler is not None:
            app.removeEventFilter(handler)
            _destroy(handler)
        _destroy(window)
        del vm, window, handler  # Python may keep this frame, with the last unhandled error of the session


class NoDisplayError(RuntimeError):
    """There is no display to open a window on."""


def _display_library(name: str) -> ctypes.CDLL | None:
    """The system library ``name``, or None when it is missing. Qt then names what it misses itself."""
    try:
        return ctypes.CDLL(name)
    except OSError:  # guardlint: ignore[exceptions/no-silent-fallback] only the check is skipped, and Qt reports it
        return None


@contextmanager
def _x11_connection() -> Generator[bool]:
    """Whether the X server that ``DISPLAY`` names lets the viewer in, asked with the library that Qt uses."""
    xcb = _display_library("libxcb.so.1")
    if xcb is None:
        yield True  # cannot tell
        return
    xcb.xcb_connect.argtypes, xcb.xcb_connect.restype = [ctypes.c_char_p, ctypes.c_void_p], ctypes.c_void_p
    xcb.xcb_connection_has_error.argtypes = xcb.xcb_disconnect.argtypes = [ctypes.c_void_p]
    connection = xcb.xcb_connect(None, None)  # never null, also when it fails
    try:
        yield not xcb.xcb_connection_has_error(connection)
    finally:
        xcb.xcb_disconnect(connection)


@contextmanager
def _wayland_connection() -> Generator[bool]:
    """Whether a Wayland compositor answers, asked with the library that Qt uses."""
    if "WAYLAND_SOCKET" in os.environ:  # an open connection that works only once: leave it to Qt
        yield True
        return
    wayland = _display_library("libwayland-client.so.0")
    if wayland is None:
        yield True  # cannot tell
        return
    wayland.wl_display_connect.argtypes, wayland.wl_display_connect.restype = [ctypes.c_char_p], ctypes.c_void_p
    wayland.wl_display_disconnect.argtypes = [ctypes.c_void_p]
    connection = wayland.wl_display_connect(None)
    try:
        yield connection is not None
    finally:
        if connection is not None:
            wayland.wl_display_disconnect(connection)


@contextmanager
def require_display() -> Generator[None]:
    """Raise ``NoDisplayError`` on Linux when no display is named, or none that Qt would try answers: Qt would abort
    the whole Python process, which no ``except`` catches. An empty variable counts as unset, as for Qt.

    Create the ``QApplication`` inside the ``with`` block. The connection made here stays open until its end, because
    some X servers quit when their last program disconnects."""
    if sys.platform != "linux":
        yield
        return
    named = [name for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM") if os.environ.get(name)]
    wayland_session = os.environ.get("XDG_SESSION_TYPE") == "wayland"  # Qt then tries the default Wayland socket
    if not named and not wayland_session:
        raise NoDisplayError(
            "The viewer cannot open a window, because there is no display: DISPLAY and WAYLAND_DISPLAY are not set. "
            "Start it on a computer with a desktop, or connect with 'ssh -X' to show the window on your own screen."
        )
    if requested := os.environ.get("QT_QPA_PLATFORM"):  # such as "wayland;xcb" or "offscreen:size=800x600"
        platforms = [entry.partition(":")[0].lower() for entry in requested.split(";") if entry]
    else:
        platforms = ["wayland", "xcb"] if "WAYLAND_DISPLAY" in named or wayland_session else ["xcb"]
    if not all(platform == "xcb" or platform.startswith("wayland") for platform in platforms):
        yield  # one that needs no display, or that is unknown here
        return
    for connect in [_x11_connection if platform == "xcb" else _wayland_connection for platform in platforms]:
        with connect() as answers:
            if answers:
                yield
                return
    if "xcb" not in platforms and "DISPLAY" in named:
        named.remove("DISPLAY")  # not tried, so not to blame
    if platforms == ["xcb"] and "WAYLAND_DISPLAY" in named:
        named.remove("WAYLAND_DISPLAY")
    values = ", ".join(f"{name}={os.environ[name]}" for name in named or ["XDG_SESSION_TYPE"])
    raise NoDisplayError(
        f"The viewer cannot open a window, because the display does not answer or refuses the connection ({values}). "
        "The setting may be left over from a connection that has closed, such as an SSH session in tmux. Connect "
        "again, and set the variable to the value that a new terminal has."
    )


def _check_widgets_are_freed() -> None:
    """Raise ``RuntimeError`` if PySide6 was first imported in another thread, with a version that crashes then.

    PySide6 takes that thread for the main one, and leaves widgets that Python deletes elsewhere half alive. From 6.12.0
    on, a signal to such a widget ends Python (pyqtgraph sends one). ``QThread.isMainThread`` does not tell: it is right
    again after the first ``QObject``. Needs a ``QApplication``."""
    version: tuple[int, ...] = PySide6.__version_info__[:2]
    if version < (6, 12):
        return  # works, though the widgets stay in memory
    freed: list[bool] = []
    widget = QtWidgets.QWidget()
    widget.destroyed.connect(lambda: freed.append(True))
    del widget
    if not freed:
        raise RuntimeError(
            "launch() cannot show a window, because PySide6 was first imported in a thread other than the main one, "
            "which would crash Python. Start Python again, and import PySide6 or launch in the main thread first."
        )


def launch(
    projdata: object = None,
    stir_path: str | os.PathLike[str] | None = None,
    demo: bool = False,
    theme: str | None = None,
    restart_on_save: bool = False,
    cache_bytes: int | None = DEFAULT_CACHE_BYTES,
    start_problem: str | None = None,
    reopen_last: bool = False,
) -> int:
    """Open the viewer. ``projdata`` may be a path (an empty one opens no data), a ``stir.ProjData`` or a
    ``ProjDataSource``. ``theme``
    None uses the theme of the last session (dark the first time). ``cache_bytes`` bounds the memory used
    to cache segments (None: unlimited).

    Blocks until the window is closed, also when the caller's Qt event loop is already running; returns the Qt
    exit code. The window, its cache and the open file are then freed. A load failure is shown in the window.
    Closing it also ends event loops started meanwhile, such as an open dialog of the caller. If the caller's event
    loop was already running, it waits for those instead: of several viewers, the last one opened returns, and is
    freed, first.
    ``restart_on_save`` is for the command line, see ``build``, and so is ``start_problem``: what went wrong before
    this start, to show in the window. ``reopen_last`` is for it too: save which data is open when the window closes,
    and open that again when a start is given none.

    Ctrl-C closes the window and raises ``KeyboardInterrupt``, in each ``launch`` that has not returned, unless the
    caller has replaced Python's handler for it (as ``asyncio.run`` does). While the viewer or the caller's own code is
    busy, a second Ctrl-C interrupts that.

    Raises ``RuntimeError`` when called from a thread other than the main one, where Qt's windows can crash Python,
    when PySide6 was first imported in another thread, or when the program has a Qt application that cannot show
    windows (a ``QCoreApplication`` or ``QGuiApplication``), and on Linux when there is no display or it does not
    answer, where Qt would end Python.
    """
    if threading.current_thread() is not threading.main_thread():
        raise RuntimeError(
            "launch() must be called from the main thread: Qt cannot show windows from another one. To keep the Python "
            "prompt while the viewer is open, start the viewer from a terminal instead."
        )
    protect_singletons()  # Python 3.11 + PySide6 6.12 would otherwise abort mid-session (see the module)
    app = cast("QtWidgets.QApplication | None", QtWidgets.QApplication.instance())
    if app is None:  # otherwise it is the GUI application of the caller (e.g. an IPython Qt event loop)
        try:
            with require_display():
                app = QtWidgets.QApplication(sys.argv[:1])
        except NoDisplayError:
            finish_restart()  # not the fault of STIR's libraries
            raise
    elif not app.inherits("QApplication"):  # Qt ends Python at the first widget
        raise RuntimeError(
            f"launch() cannot show a window, because this program has a {app.metaObject().className()}. Create a "
            "PySide6.QtWidgets.QApplication in its place. Unlike a QCoreApplication, it needs a display."
        )
    _check_widgets_are_freed()
    settings = open_settings()
    theme = theme or saved_theme(settings) or DEFAULT_PALETTE.name
    if theme not in PALETTES:
        raise ValueError(f"unknown theme {theme!r}; choose from {sorted(PALETTES)}")
    log_path = start_log(config_dir())
    try:
        # passed on without a name here: it would keep them alive until after the collection below
        return _show_viewer(
            app,
            *build(stir_path, theme, settings, restart_on_save, cache_bytes, str(log_path or "")),
            projdata,
            demo,
            start_problem,
            settings if reopen_last else None,
        )
    finally:
        gc.collect()  # the view model and the window refer to each other; do not keep the cache until some later run
        return_freed_memory()


launch_GUI = launch  # name of the entry point of the old PyQt5 tool (stir.projdata_visualisation.launch_GUI)
