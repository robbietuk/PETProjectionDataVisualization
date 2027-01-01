# SPDX-License-Identifier: Apache-2.0
"""``launch`` from Python: it blocks until its own window is closed, then frees everything it opened (#103).
Real PySide6, offscreen."""

import gc
import os
import signal
import subprocess
import sys
import weakref
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from fakes import small_demo
from helpers import fake_install
from pet_projection_data_visualization import app as app_module
from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions, save_path
from pet_projection_data_visualization.system.app_icon import APP_ID
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LoadMessage, ViewerViewModel

GIVE_UP_MS = 30_000  # a launch that does not return by itself is ended, so that the test fails instead of hanging


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def give_up_timer(app: QtWidgets.QApplication):
    timer = QtCore.QTimer()
    timer.setSingleShot(True)
    timer.setInterval(GIVE_UP_MS)
    yield timer
    timer.stop()


@pytest.fixture
def opened(app: QtWidgets.QApplication, monkeypatch, give_up_timer: QtCore.QTimer):
    """Weak references to the (view model, window, data set) of every launch. Each window closes itself soon
    after it is shown."""
    refs: list[tuple[weakref.ref, weakref.ref, weakref.ref]] = []
    real_build = app_module.build

    def build(*args, **kwargs):
        vm, window = real_build(*args, **kwargs)
        # The time to give up counts for each launch, from here. Before this, launch sets the theme, which also
        # restyles what earlier tests left behind: seconds for each launch on a slow runner.
        give_up_timer.start()

        # weak references only: Qt may keep a timer's callback, and what it refers to, for longer than the launch
        vm_ref, window_ref = weakref.ref(vm), weakref.ref(window)

        def close():
            open_vm, open_window = vm_ref(), window_ref()
            if open_vm is None or open_window is None:  # the test closed it earlier
                return
            refs.append((vm_ref, window_ref, weakref.ref(open_vm.pane._dataset)))
            open_window.close()

        QtCore.QTimer.singleShot(50, close)
        return vm, window

    monkeypatch.setattr(app_module, "build", build)
    return refs


@pytest.fixture(autouse=True)
def gave_up(app: QtWidgets.QApplication, give_up_timer: QtCore.QTimer):
    """Ends a launch that hangs, and records that it had to."""
    calls: list[bool] = []
    give_up_timer.timeout.connect(lambda: (calls.append(True), app.exit(99)))
    give_up_timer.start()
    return calls


def _all_freed(opened) -> bool:
    assert opened  # at least one window was open and has been closed
    return all(ref() is None for refs in opened for ref in refs)


def _shown_window() -> ViewerWindow:
    (window,) = (w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, ViewerWindow) and w.isVisible())
    return window


def test_launch_frees_the_window_the_view_model_and_the_data(opened):
    gc.disable()  # launch itself frees them, not a later garbage collection
    try:
        for _ in range(3):
            assert app_module.launch(small_demo()) == 0
        assert len(opened) == 3
        assert _all_freed(opened)
    finally:
        gc.enable()


def test_launch_with_demo_shows_the_demo_data(opened, gave_up):
    shown = []

    def close():
        window = _shown_window()
        shown.append(window.vm.source_label)
        window.close()

    QtCore.QTimer.singleShot(20, close)
    assert app_module.launch(demo=True) == 0
    assert shown == ["demo phantom (synthetic)"] and not gave_up


def test_the_window_has_the_icon_and_the_callers_application_keeps_its_own(app: QtWidgets.QApplication, opened):
    shown = []

    def close():
        window = _shown_window()
        shown.extend(size.width() for size in window.windowIcon().availableSizes())
        window.close()

    before = app.windowIcon().cacheKey()
    QtCore.QTimer.singleShot(20, close)
    assert app_module.launch(demo=True) == 0
    assert {16, 32, 256} <= set(shown)
    assert app.windowIcon().cacheKey() == before


@pytest.mark.parametrize("frozen", [False, True])
def test_an_application_of_the_viewers_own_tells_the_desktop_its_icon(app, monkeypatch, frozen: bool):
    told = []

    class Application:
        def setWindowIcon(self, icon: QtGui.QIcon) -> None:
            told.append("icon" if icon.availableSizes() else "empty icon")

        def setDesktopFileName(self, name: str) -> None:
            told.append(name)

    monkeypatch.setattr(app_module, "is_frozen", lambda: frozen)
    monkeypatch.setattr(app_module, "separate_from_python", lambda: told.append("own button"))
    monkeypatch.setattr(app_module.sys, "platform", "linux")
    app_module._introduce(Application())  # type: ignore[arg-type]  # a stand-in
    assert told == ([APP_ID] if frozen else ["own button", "icon"])


def test_launch_passes_its_options_on_and_starts_the_log(opened, gave_up, monkeypatch, tmp_path: Path):
    monkeypatch.setenv("PET_PDV_CONFIG_DIR", str(tmp_path / "config"))
    asked: list[tuple[object, object]] = []
    monkeypatch.setattr(app_module, "make_source", lambda obj, path: asked.append((obj, path)) or small_demo())
    monkeypatch.setattr(app_module, "probe_stir", lambda path: (True, f"STIR in {path}"))
    seen = {}

    def close():
        window = _shown_window()
        vm = window.vm
        seen.update(theme=window.palette_tokens.name, status=vm.stir_status, cache=vm.cache_bytes, log=vm._log_path)
        assert isinstance(vm._stir_service, StirSetupActions)
        seen["restart"] = vm._stir_service._restartable
        window.close()

    QtCore.QTimer.singleShot(20, close)
    options = {"stir_path": "/my/stir", "theme": "light", "restart_on_save": True, "cache_bytes": 5 << 20}
    assert app_module.launch("a.hs", **options) == 0
    log = tmp_path / "config" / "viewer.log"
    assert asked == [("a.hs", "/my/stir")] and not gave_up
    assert seen == {
        "theme": "light",
        "status": "STIR in /my/stir",
        "cache": 5 << 20,
        "log": str(log),
        "restart": True,
    }
    assert "Loaded" in log.read_text("utf-8")


SCRIPT = """
import os, sys, tracemalloc, weakref
import numpy as np
from PySide6 import QtCore, QtWidgets
from pet_projection_data_visualization.app import launch
from pet_projection_data_visualization.view.window import ViewerWindow

path, size = sys.argv[1], np.load(sys.argv[1]).nbytes
app = QtWidgets.QApplication([])
opened = []


def read_and_close():
    (window,) = (w for w in app.topLevelWidgets() if isinstance(w, ViewerWindow))
    pane = window.vm.pane
    assert window.vm.loaded and pane.image.data.max() > 0, window.vm.error
    opened.append([weakref.ref(o) for o in (window, window.vm, pane._dataset)])
    window.close()


tracemalloc.start()
for turn in range(1, 5):
    QtCore.QTimer.singleShot(50, read_and_close)
    assert launch(path) == 0
    assert len(opened) == turn, "the window was not opened again"
    assert all(ref() is None for ref in opened[-1]), f"launch {turn} kept its window or data"
    kept = tracemalloc.get_traced_memory()[0]
    assert kept < size / 2, f"after launch {turn}, {kept} bytes are kept of a file with {size}"
print("freed", len(opened), flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down (see conftest.py), which is not what is tested
"""


def test_a_plain_python_script_opens_reads_closes_and_reopens_a_file(tmp_path: Path):
    """As a user does it: one Python process, no notebook, the same file opened again and again."""
    data, script = tmp_path / "scan.npy", tmp_path / "script.py"
    np.save(data, np.arange(60 * 400 * 400, dtype=np.float32).reshape(60, 400, 400))  # 38 MB
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), str(data)], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0 and "freed 4" in done.stdout, done.stderr


THREAD_SCRIPT = """
import os, threading
from PySide6 import QtCore, QtWidgets
from pet_projection_data_visualization.app import launch

errors = []


def run():
    try:
        launch(demo=True)
    except RuntimeError as error:
        errors.append(str(error))


thread = threading.Thread(target=run)
thread.start()
thread.join()
assert len(errors) == 1 and "main thread" in errors[0], errors
assert QtWidgets.QApplication.instance() is None, "the refused launch left a QApplication in its thread"

app = QtWidgets.QApplication([])
QtCore.QTimer.singleShot(50, app.closeAllWindows)
assert launch(demo=True) == 0
print("launched from the main thread", flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down (see conftest.py), which is not what is tested
"""


def test_launch_from_another_thread_is_refused_and_python_goes_on(tmp_path: Path):
    """It used to end Python with a segmentation fault (#127), hence the process of its own."""
    script = tmp_path / "script.py"
    script.write_text(THREAD_SCRIPT, encoding="utf-8")
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0 and "launched from the main thread" in done.stdout, done.stderr


IMPORT_SCRIPT = """
import importlib, os, sys, threading, time

thread = threading.Thread(target=importlib.import_module, args=("PySide6.QtCore",))
thread.start()
thread.join()

import PySide6
from PySide6 import QtCore, QtWidgets
from pet_projection_data_visualization.app import launch

app = QtWidgets.QApplication([]) if "own" in sys.argv else None


def close():  # from a thread, as a timer needs an application, which launch may have to make
    while (app := QtWidgets.QApplication.instance()) is None:
        time.sleep(0.1)
    time.sleep(3)
    QtCore.QMetaObject.invokeMethod(app, "closeAllWindows", QtCore.Qt.ConnectionType.QueuedConnection)


threading.Thread(target=close, daemon=True).start()
try:
    launch(demo=True)
except RuntimeError as error:
    assert "first imported in a thread" in str(error), error
    refused = True
else:
    refused = False
assert refused == (PySide6.__version_info__[:3] >= (6, 12, 0))
print("Python goes on", flush=True)
os._exit(0)  # see THREAD_SCRIPT
"""


@pytest.mark.parametrize("application", ["own", "none"])
def test_launch_after_an_import_of_pyside_in_another_thread_does_not_end_python(tmp_path: Path, application: str):
    """With PySide6 6.12 it was a segmentation fault (#272)."""
    script = tmp_path / "script.py"
    script.write_text(IMPORT_SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), application], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0 and "Python goes on" in done.stdout, done.stderr


NO_DISPLAY_SCRIPT = """
import os
import sys

from PySide6 import QtCore, QtWidgets

from pet_projection_data_visualization.app import launch

try:
    launch(demo=True)
except RuntimeError as error:
    assert sys.argv[1] in str(error), error
else:
    raise AssertionError("launch returned")
assert QtWidgets.QApplication.instance() is None, "the refused launch left a QApplication"

# a program that already has a QApplication found a platform without these variables
app = QtWidgets.QApplication(["script", "-platform", "offscreen"])
QtCore.QTimer.singleShot(50, app.closeAllWindows)
assert launch(demo=True) == 0
print("launched in the caller's application", flush=True)
os._exit(0)  # as in THREAD_SCRIPT
"""


def _without_display() -> dict[str, str]:
    names = ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM", "XDG_SESSION_TYPE")
    return {name: value for name, value in os.environ.items() if name not in names}


@pytest.mark.skipif(sys.platform != "linux", reason="Windows and macOS always have a display")
@pytest.mark.parametrize(
    ("variables", "message"),
    [({}, "no display"), ({"DISPLAY": ":4321"}, "does not answer")],
    ids=["unset", "dead"],
)
def test_launch_without_a_display_is_refused_and_python_goes_on(
    tmp_path: Path, variables: dict[str, str], message: str
):
    """Qt used to abort Python (#297, #381), hence the process of its own."""
    script = tmp_path / "script.py"
    script.write_text(NO_DISPLAY_SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), message],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=_without_display() | variables,
    )
    assert done.returncode == 0 and "launched in the caller's application" in done.stdout, done.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="Windows and macOS always have a display")
def test_the_command_line_says_that_there_is_no_display():
    command = [sys.executable, "-m", "pet_projection_data_visualization", "--demo"]
    done = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False, env=_without_display())
    assert done.returncode == 1 and "no display" in done.stderr and "Traceback" not in done.stderr, done.stderr


APPLICATION_SCRIPT = """
import os, sys
from PySide6 import QtCore, QtGui
from pet_projection_data_visualization.app import launch

kind = sys.argv[1]
app = getattr(QtCore, kind, None) or getattr(QtGui, kind)
app = app([])
try:
    launch(demo=True)
except RuntimeError as error:
    assert f"has a {kind}." in str(error) and "QtWidgets.QApplication" in str(error), error
    print("Python goes on", flush=True)
os._exit(0)  # as in THREAD_SCRIPT
"""


@pytest.mark.parametrize("kind", ["QCoreApplication", "QGuiApplication"])
def test_launch_in_a_program_whose_application_has_no_windows_does_not_end_python(tmp_path: Path, kind: str):
    """Qt aborted Python at the first widget (#447), hence the process of its own."""
    script = tmp_path / "script.py"
    script.write_text(APPLICATION_SCRIPT, encoding="utf-8")
    done = subprocess.run([sys.executable, str(script), kind], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0 and "Python goes on" in done.stdout, done.stderr


def test_launch_frees_everything_after_playback(opened):
    """The play timer must not go on reading slices for a window that is gone."""
    ticks = []

    def play():
        window = _shown_window()
        window.vm.pane.set_playing(True)
        window._timer.timeout.connect(lambda: ticks.append(1))

    QtCore.QTimer.singleShot(0, play)
    app_module.launch(small_demo())
    assert _all_freed(opened)
    ticks.clear()
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(150, loop.quit)
    loop.exec()
    assert ticks == []


def test_work_put_off_until_later_is_dropped_with_the_window(app: QtWidgets.QApplication, opened, monkeypatch):
    """Closed before its layout had settled, the window placed the cursor readout on a plot that was gone."""
    errors = []
    monkeypatch.setattr(app_module.sys, "excepthook", lambda _type, error, _traceback: errors.append(str(error)))

    def close():
        window = _shown_window()
        QtWidgets.QApplication.sendEvent(window.pane.plot.vb, QtWidgets.QGraphicsSceneResizeEvent())
        opened.append(tuple(weakref.ref(o) for o in (window.vm, window, window.vm.pane._dataset)))
        window.close()

    QtCore.QTimer.singleShot(20, close)
    app_module.launch(small_demo())
    app.processEvents()
    assert errors == []
    assert _all_freed(opened)


def test_launch_frees_the_handler_for_documents_from_macos(opened, monkeypatch):
    handlers = []
    real_install = app_module.install_file_open_handler

    def install(*args):
        handler = real_install(*args)
        handlers.append(weakref.ref(handler))
        return handler

    monkeypatch.setattr(app_module, "install_file_open_handler", install)
    monkeypatch.setattr(app_module.sys, "platform", "darwin")
    app_module.launch(small_demo())
    assert len(handlers) == 1 and handlers[0]() is None
    assert _all_freed(opened)


def test_launch_inside_a_running_event_loop_blocks_until_the_window_is_closed(opened, gave_up):
    """Called from a slot of the caller's own Qt program, or in a session whose Qt loop is running."""
    outer, results = QtCore.QEventLoop(), []

    def slot():
        try:
            results.append(app_module.launch(small_demo()))
            results.append(len(opened))  # 1: the window was open and has been closed
        finally:
            outer.quit()

    QtCore.QTimer.singleShot(0, slot)
    outer.exec()
    assert results == [0, 1] and not gave_up
    assert _all_freed(opened)


def test_the_callers_next_event_loop_runs_after_launch(app: QtWidgets.QApplication, opened, gave_up):
    """The event with which Qt quits after the last window stayed behind, and ended a dialog opened later (#394)."""
    assert app_module.launch(small_demo()) == 0
    app.processEvents()
    loop, ran = QtCore.QEventLoop(), []
    QtCore.QTimer.singleShot(0, lambda: (ran.append(True), loop.quit()))
    loop.exec()
    assert ran and not gave_up


def test_launch_returns_when_its_window_closes_though_the_caller_has_another_open(opened, gave_up):
    other = QtWidgets.QWidget()
    other.show()
    try:
        assert app_module.launch(small_demo()) == 0
        assert not gave_up
        assert other.isVisible()
    finally:
        other.close()
        other.deleteLater()


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("when", ["loading", "showing"])
@pytest.mark.parametrize("how", ["closed", "deleted"])
def test_launch_returns_when_its_window_goes_before_its_event_loop_starts(
    app: QtWidgets.QApplication, monkeypatch, gave_up, nested, when, how
):
    """For example by a timer of the caller that runs while the window is loading or being shown (#221)."""
    show, load, shown = ViewerWindow.show, ViewerViewModel.load, []

    def end(window: ViewerWindow) -> None:
        window.close() if how == "closed" else app_module._destroy(window)

    def show_and_end(self):
        shown.append(True)
        show(self)
        if when == "showing":
            end(self)

    def load_and_end(self, obj):
        loaded = load(self, obj)
        if when == "loading":
            end(next(w for w in app.topLevelWidgets() if isinstance(w, ViewerWindow) and w.vm is self))
        return loaded

    monkeypatch.setattr(ViewerWindow, "show", show_and_end)
    monkeypatch.setattr(ViewerViewModel, "load", load_and_end)
    outer, results = QtCore.QEventLoop(), []

    def slot():
        try:
            results.append(app_module.launch(small_demo()))
        finally:
            outer.quit()

    if nested:
        QtCore.QTimer.singleShot(0, slot)
        outer.exec()
    else:
        slot()
    assert results == [0] and not gave_up
    assert shown == ([True] if when == "showing" else [])  # a window that has gone is not shown again

    QtCore.QTimer.singleShot(50, lambda: app.exit(7))
    assert app.exec() == 7  # the caller's next event loop does not end at once


def test_launch_returns_where_closing_the_last_window_does_not_quit(app: QtWidgets.QApplication, opened, gave_up):
    """Programs and Python shells with their own Qt loop often switch that off."""
    app.setQuitOnLastWindowClosed(False)
    try:
        assert app_module.launch(small_demo()) == 0
        assert not gave_up
    finally:
        app.setQuitOnLastWindowClosed(True)


def test_a_message_still_to_appear_does_not_keep_the_window(opened):
    """The pop-up about a data file is put off a moment; the window may be gone by then."""
    refs = []

    def close():
        window = _shown_window()
        refs.append([weakref.ref(o) for o in (window, window.vm)])
        window.vm.load_message = LoadMessage("text", "scan.hs", "")
        window.close()

    QtCore.QTimer.singleShot(20, close)
    app_module.launch(small_demo())
    assert _all_freed(refs)


@pytest.mark.parametrize("nested", [False, True])
def test_launch_returns_when_the_caller_deletes_the_window(opened, gave_up, nested):
    outer, results = QtCore.QEventLoop(), []

    def delete():
        _shown_window().deleteLater()

    def slot():
        QtCore.QTimer.singleShot(20, delete)
        try:
            results.append(app_module.launch(small_demo()))
        finally:
            outer.quit()

    if nested:
        QtCore.QTimer.singleShot(0, slot)
        outer.exec()
    else:
        slot()
    assert results == [0] and not gave_up


@pytest.mark.parametrize("deleted_too", [False, True])
def test_an_event_loop_of_the_caller_works_after_launch(opened, deleted_too):
    """Qt runs a deletion asked for in the last moment after its loop has ended; that must not end the next loop."""

    def close():
        window = _shown_window()
        if deleted_too:
            window.deleteLater()
        window.close()

    QtCore.QTimer.singleShot(20, close)
    app_module.launch(small_demo())
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(0, lambda: loop.exit(7))
    assert loop.exec() == 7


def test_an_error_in_the_callers_own_code_does_not_keep_the_viewer(opened, monkeypatch):
    """Python remembers the last unhandled error with the frames it passed through, and what they refer to."""
    last = []
    monkeypatch.setattr(app_module.sys, "excepthook", lambda *error: last.append(error))

    def fail():
        raise RuntimeError("not about the viewer")

    QtCore.QTimer.singleShot(20, fail)
    app_module.launch(small_demo())
    assert len(last) == 1
    assert _all_freed(opened)


@pytest.mark.skipif(sys.platform != "linux", reason="sets LD_LIBRARY_PATH")
@pytest.mark.parametrize("ends_in", ["app", "data", "nothing"])
def test_the_command_line_opens_a_window_after_a_start_that_ended_without_one(tmp_path: Path, ends_in: str):
    """The library folder of the saved STIR ends the restarted viewer. A crash while a file is read is another matter."""
    inst, config = fake_install(tmp_path / "inst"), tmp_path / "config"
    save_path(str(inst), config / "config.json", needs_library_path=True)
    script = tmp_path / "viewer.py"
    script.write_text(
        f"""
import os, sys
from pet_projection_data_visualization import _library_path, cli
from pet_projection_data_visualization.stir_interface import stir_config
from pet_projection_data_visualization.model import StirCheck

_library_path.restart_command = lambda args, python: [python, __file__, *args]
stir_config.check_stir = lambda *a, **k: StirCheck(False, "the libraries do not fit")
bad = {str(inst / "lib")!r} in os.environ.get("LD_LIBRARY_PATH", "")
if bad and {ends_in!r} == "app":
    os.abort()
from PySide6 import QtCore
from pet_projection_data_visualization import app
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel
if bad and {ends_in!r} == "data":
    ViewerViewModel.load = lambda *_: os.abort()
def show(self, show=ViewerWindow.show):
    show(self)
    print("shown", self.vm.error, flush=True)  # with the path of the libraries, and the reason in the log
    QtCore.QTimer.singleShot(100, self.close)
ViewerWindow.show = show
sys.exit(cli.main(sys.argv[1:]))
""",
        encoding="utf-8",
    )
    env = {**os.environ, "PET_PDV_CONFIG_DIR": str(config), "QT_QPA_PLATFORM": "offscreen"}
    env.pop("LD_LIBRARY_PATH", None)

    def start(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(script), *args], env=env, capture_output=True, text=True, timeout=60, check=False
        )

    if ends_in == "nothing":  # libraries that fit
        assert start().returncode == 0 and not (config / "stir-start.json").exists()
        env = {k: v for k, v in env.items() if k not in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")}
        env["XDG_SESSION_TYPE"] = ""
        assert "there is no display" in start().stderr and not (config / "stir-start.json").exists()
        return
    first = start("a.npy")
    assert first.returncode == -signal.SIGABRT and "shown" not in first.stdout
    second = start()
    assert second.returncode == 0, second.stderr
    assert "shown" in second.stdout
    log = (config / "viewer.log").read_text(encoding="utf-8")
    for text, where in ((str(inst / "lib"), second.stdout), ("the libraries do not fit", log)):
        assert (text in where) == (ends_in == "app")


CTRL_C_SCRIPT = """
import os, signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)  # as in a terminal, also if the test run ignores Ctrl-C
from PySide6 import QtCore, QtWidgets
from pet_projection_data_visualization.app import launch

app = QtWidgets.QApplication([])
QtCore.QTimer.singleShot(500, lambda: print("running", flush=True))
result = []


def run():
    try:
        launch(demo=True)
    except KeyboardInterrupt:
        result.append("interrupted")
    app.quit()


if sys.argv[1] == "nested":
    QtCore.QTimer.singleShot(0, run)
    app.exec()
else:
    run()
open_windows = [w for w in app.topLevelWidgets() if w.isVisible()]
print(result, open_windows, signal.getsignal(signal.SIGINT) is signal.default_int_handler, flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down
"""


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send Ctrl-C to one child process only")
@pytest.mark.parametrize("where", ["script", "nested"])
def test_ctrl_c_closes_the_window_and_interrupts_the_script(tmp_path: Path, where: str):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PET_PDV_CONFIG_DIR=str(tmp_path))
    command = [sys.executable, "-c", CTRL_C_SCRIPT, where]
    with subprocess.Popen(command, env=env, stdout=subprocess.PIPE, text=True) as script:
        try:
            assert script.stdout is not None and script.stdout.readline() == "running\n"
            script.send_signal(signal.SIGINT)  # and nothing else happens: no mouse, no key
            out, _ = script.communicate(timeout=20)
        finally:
            script.kill()
    assert out == "['interrupted'] [] True\n"
    assert (tmp_path / "viewer.ini").exists()  # closed as by hand: the settings are saved


@pytest.fixture
def pythons_ctrl_c():
    """Python's own handler, also if the test run ignores Ctrl-C."""
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, before)


def test_ctrl_c_frees_everything_too(opened, pythons_ctrl_c):
    QtCore.QTimer.singleShot(0, lambda: signal.raise_signal(signal.SIGINT))
    with pytest.raises(KeyboardInterrupt) as caught:
        app_module.launch(small_demo())
    assert _all_freed(opened)
    assert caught.value.__traceback__ is not None  # held until here, with its frames


def test_ctrl_c_while_loading_is_not_lost(monkeypatch, pythons_ctrl_c, gave_up):
    def load(self: ViewerViewModel, obj: object, load=ViewerViewModel.load) -> bool:
        signal.raise_signal(signal.SIGINT)
        return load(self, obj)

    monkeypatch.setattr(ViewerViewModel, "load", load)
    with pytest.raises(KeyboardInterrupt):
        app_module.launch(small_demo())  # no one closes the window
    assert not gave_up


def test_a_second_ctrl_c_interrupts_code_that_does_not_end(opened, pythons_ctrl_c):
    interrupted: list[bool] = []

    def busy() -> None:
        signal.raise_signal(signal.SIGINT)
        try:
            signal.raise_signal(signal.SIGINT)
        except KeyboardInterrupt:
            interrupted.append(True)

    QtCore.QTimer.singleShot(0, busy)
    with pytest.raises(KeyboardInterrupt):
        app_module.launch(small_demo())
    assert interrupted == [True]


def test_a_second_ctrl_c_while_the_window_closes_does_not_keep_it_open(monkeypatch, pythons_ctrl_c, gave_up):
    def close(self: ViewerWindow, close=ViewerWindow.close) -> bool:
        signal.raise_signal(signal.SIGINT)
        return close(self)

    monkeypatch.setattr(ViewerWindow, "close", close)
    QtCore.QTimer.singleShot(0, lambda: signal.raise_signal(signal.SIGINT))
    with pytest.raises(KeyboardInterrupt):
        app_module.launch(small_demo())
    assert not gave_up
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


@pytest.fixture
def two_viewers(gave_up):
    """Opens two viewers from a running event loop, the second while the first waits. ``launch`` calls the function
    given to it once both are shown, and returns how each viewer ended, the second first."""

    def launch(then, nested: bool = True) -> list[tuple[str, str]]:
        ended: list[tuple[str, str]] = []
        outer = QtCore.QEventLoop()

        def run(name: str) -> None:
            try:
                app_module.launch(small_demo())
                ended.append((name, "closed"))
            except KeyboardInterrupt:
                ended.append((name, "interrupted"))

        def first() -> None:
            QtCore.QTimer.singleShot(0, second)
            run("first")
            outer.quit()

        def second() -> None:
            QtCore.QTimer.singleShot(0, then)
            run("second")

        if nested:
            QtCore.QTimer.singleShot(0, first)
            outer.exec()
        else:
            first()
        assert not gave_up
        return ended

    return launch


@pytest.mark.parametrize("nested", [True, False])
def test_ctrl_c_closes_all_viewers_of_a_running_program(monkeypatch, pythons_ctrl_c, two_viewers, nested: bool):
    """The second one stayed open, and kept the first launch from returning (#446)."""
    saved, errors = [], []
    monkeypatch.setattr(ViewerWindow, "save_settings", lambda _self: saved.append(True))
    monkeypatch.setattr(app_module.sys, "excepthook", lambda *error: errors.append(error))
    ended = two_viewers(lambda: signal.raise_signal(signal.SIGINT), nested)
    assert ended == [("second", "interrupted"), ("first", "interrupted")] and not errors
    assert len(saved) == 2  # both closed as by hand
    assert signal.getsignal(signal.SIGINT) is signal.default_int_handler


def test_ctrl_c_still_closes_the_first_viewer_after_the_second(monkeypatch, pythons_ctrl_c, two_viewers):
    shown: list[weakref.ref] = []
    show = ViewerWindow.show
    monkeypatch.setattr(ViewerWindow, "show", lambda self: (shown.append(weakref.ref(self)), show(self)))

    def close_second() -> None:
        second = shown[1]()
        assert second is not None
        second.close()
        QtCore.QTimer.singleShot(50, lambda: signal.raise_signal(signal.SIGINT))

    assert two_viewers(close_second) == [("second", "closed"), ("first", "interrupted")]


def test_ctrl_c_while_a_second_viewer_is_being_made_closes_it_too(monkeypatch, pythons_ctrl_c, two_viewers):
    real_build, built = app_module.build, []

    def build(*args, **kwargs):
        built.append(True)
        if len(built) == 2:
            signal.raise_signal(signal.SIGINT)
        return real_build(*args, **kwargs)

    monkeypatch.setattr(app_module, "build", build)
    assert two_viewers(lambda: None) == [("second", "interrupted"), ("first", "interrupted")]


@pytest.mark.parametrize("ends_by", ["hand", "ctrl_c"])
def test_a_viewer_opened_after_ctrl_c_stays_until_the_next_one(monkeypatch, pythons_ctrl_c, two_viewers, ends_by: str):
    """The program can open one while the first launch, whose window has closed, has not returned yet."""
    third: list[object] = []
    errors: list[object] = []
    monkeypatch.setattr(app_module.sys, "excepthook", lambda *error: errors.append(error))
    real_launch = app_module.launch

    def end_third() -> None:
        third.append(_shown_window().isVisible())
        if ends_by == "hand":
            _shown_window().close()
        else:
            signal.raise_signal(signal.SIGINT)

    def launch(*args, **kwargs):
        try:
            return real_launch(*args, **kwargs)
        except KeyboardInterrupt:
            if not third:
                third.append(None)
                QtCore.QTimer.singleShot(300, end_third)
                try:
                    third.append(real_launch(small_demo()))
                except KeyboardInterrupt:
                    third.append("interrupted")
            raise

    monkeypatch.setattr(app_module, "launch", launch)
    assert two_viewers(lambda: signal.raise_signal(signal.SIGINT)) == [
        ("second", "interrupted"),
        ("first", "interrupted"),
    ]
    assert third == [None, True, 0 if ends_by == "hand" else "interrupted"] and not errors


@pytest.mark.parametrize("handler", [signal.SIG_IGN, "own"])
def test_two_viewers_leave_the_callers_ctrl_c_handler_alone(two_viewers, handler):
    wanted = _own_handler if handler == "own" else handler
    before = signal.signal(signal.SIGINT, wanted)
    during: list[object] = []

    def close() -> None:
        during.append(signal.getsignal(signal.SIGINT))
        QtWidgets.QApplication.closeAllWindows()

    try:
        assert two_viewers(close) == [("second", "closed"), ("first", "closed")]
        assert during == [wanted] and signal.getsignal(signal.SIGINT) == wanted
    finally:
        signal.signal(signal.SIGINT, before)


def _own_handler(_signal: int, _frame: object) -> None:
    """What a program may do at Ctrl-C."""


@pytest.mark.parametrize("handler", [signal.SIG_IGN, signal.SIG_DFL, _own_handler])
def test_launch_leaves_the_callers_ctrl_c_handler_alone(opened, monkeypatch, handler):
    during: list[object] = []
    monkeypatch.setattr(ViewerWindow, "save_settings", lambda _self: during.append(signal.getsignal(signal.SIGINT)))
    before = signal.signal(signal.SIGINT, handler)
    try:
        assert app_module.launch(small_demo()) == 0
        assert during == [handler] and signal.getsignal(signal.SIGINT) == handler
    finally:
        signal.signal(signal.SIGINT, before)


def test_a_ctrl_c_handler_set_while_the_window_is_open_stays(opened, monkeypatch):
    monkeypatch.setattr(ViewerWindow, "save_settings", lambda _self: signal.signal(signal.SIGINT, _own_handler))
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        assert app_module.launch(small_demo()) == 0
        assert signal.getsignal(signal.SIGINT) is _own_handler
    finally:
        signal.signal(signal.SIGINT, before)


# ---- the path given to launch, or on the command line (#41) ----------------------------------------------------
@pytest.fixture
def opened_paths(monkeypatch, tmp_path: Path):
    """What each launch showed: (path, error)."""
    seen: list[tuple[str, str | None]] = []
    monkeypatch.setitem(sys.modules, "stir", None)
    monkeypatch.setenv("HOME", str(tmp_path))  # POSIX
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    np.save(tmp_path / "a b.npy", np.zeros((4, 3, 5), dtype=np.float32))

    def show_and_close(self):
        seen.append((self.vm.source_path, self.vm.error))
        self.close()

    monkeypatch.setattr(ViewerWindow, "show", show_and_close)
    return seen


@pytest.mark.parametrize("given", ["{}", '"{}"', "'{}'", " {} "])
@pytest.mark.parametrize("folder", ["whole", "~"])
def test_launch_opens_a_path_as_people_paste_it(opened_paths, tmp_path: Path, given: str, folder: str):
    path = str(tmp_path / "a b.npy")
    app_module.launch(given.format(path if folder == "whole" else "~/a b.npy"))
    ((shown, error),) = opened_paths
    assert error is None and Path(shown) == Path(path)


def test_launch_opens_a_path_object(opened_paths, tmp_path: Path):
    app_module.launch(Path("~/a b.npy"))
    ((shown, error),) = opened_paths
    assert error is None and Path(shown) == tmp_path / "a b.npy"


@pytest.mark.parametrize("given", ["", "  ", '""'])
def test_an_empty_path_opens_the_viewer_without_data(opened_paths, given: str):
    app_module.launch(given)
    assert opened_paths == [("", None)]


def test_the_command_line_opens_an_empty_path_without_data(opened_paths):
    from pet_projection_data_visualization.cli import main

    assert main([""]) == 0
    assert opened_paths == [("", None)]


def test_launch_with_a_folder_says_that_it_is_one(opened_paths, tmp_path: Path):
    app_module.launch(str(tmp_path))
    ((shown, error),) = opened_paths
    assert shown == "" and error is not None and "is a folder" in error and "STIR" not in error


def test_the_save_dialog_starts_where_the_viewer_can_save(app: QtWidgets.QApplication, tmp_path, monkeypatch):
    """Without a data file: in the working folder, or at home if that is ``/`` (#461)."""
    vm, window = app_module.build()
    try:
        home = tmp_path / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.chdir(tmp_path)
        assert vm.picture_start() == "slice.png"
        monkeypatch.chdir(tmp_path.anchor)
        assert vm.picture_start() == str(home / "slice.png")

        def gone():
            raise FileNotFoundError

        monkeypatch.setattr(Path, "cwd", gone)
        assert vm.picture_start() == "slice.png"
    finally:
        window.close()
        window.deleteLater()
