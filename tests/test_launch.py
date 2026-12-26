# SPDX-License-Identifier: Apache-2.0
"""``launch`` from Python: it blocks until its own window is closed, then frees everything it opened (#103).
Real PySide6, offscreen."""

import gc
import os
import weakref

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from fakes import small_demo
from pet_projection_data_visualization import app as app_module
from pet_projection_data_visualization.view.window import ViewerWindow

GIVE_UP_MS = 5000  # a launch that does not return by itself is ended, so that the test fails instead of hanging


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def opened(app: QtWidgets.QApplication, monkeypatch):
    """Weak references to the (view model, window, data set) of every launch. Each window closes itself soon
    after it is shown."""
    refs: list[tuple[weakref.ref, weakref.ref, weakref.ref]] = []
    real_build = app_module.build

    def build(*args, **kwargs):
        vm, window = real_build(*args, **kwargs)

        # weak references only: Qt may keep a timer's callback, and what it refers to, for longer than the launch
        vm_ref, window_ref = weakref.ref(vm), weakref.ref(window)

        def close():
            open_vm, open_window = vm_ref(), window_ref()
            if open_vm is None or open_window is None:  # the test closed it earlier
                return
            refs.append((vm_ref, window_ref, weakref.ref(open_vm.pane.dataset)))
            open_window.close()

        QtCore.QTimer.singleShot(50, close)
        return vm, window

    monkeypatch.setattr(app_module, "build", build)
    yield refs


@pytest.fixture
def gave_up(app: QtWidgets.QApplication):
    """Ends a launch that hangs, and records that it had to."""
    calls: list[bool] = []
    timer = QtCore.QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: (calls.append(True), app.exit(99)))
    timer.start(GIVE_UP_MS)
    yield calls
    timer.stop()


def _all_freed(opened) -> bool:
    assert opened  # at least one window was open and has been closed
    return all(ref() is None for refs in opened for ref in refs)


def _shown_window() -> ViewerWindow:
    (window,) = (
        w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, ViewerWindow) and w.isVisible()
    )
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
        opened.append(tuple(weakref.ref(o) for o in (window.vm, window, window.vm.pane.dataset)))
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
        results.append(app_module.launch(small_demo()))
        results.append(len(opened))  # 1: the window was open and has been closed
        outer.quit()

    QtCore.QTimer.singleShot(0, slot)
    outer.exec()
    assert results == [0, 1] and not gave_up
    assert _all_freed(opened)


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


def test_launch_returns_where_closing_the_last_window_does_not_quit(app: QtWidgets.QApplication, opened, gave_up):
    """Programs and Python shells with their own Qt loop often switch that off."""
    app.setQuitOnLastWindowClosed(False)
    try:
        assert app_module.launch(small_demo()) == 0
        assert not gave_up
    finally:
        app.setQuitOnLastWindowClosed(True)

