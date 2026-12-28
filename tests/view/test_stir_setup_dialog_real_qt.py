# SPDX-License-Identifier: Apache-2.0
"""The STIR setup window with real PySide6, offscreen, and stubbed Test/Save/restart."""

import os
import sys
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtTest, QtWidgets

from helpers import need
from pet_projection_data_visualization.model import StirCheck
from pet_projection_data_visualization.sources.loader import make_source
from pet_projection_data_visualization.view import stir_setup_dialog
from pet_projection_data_visualization.view import window as window_module
from pet_projection_data_visualization.view.stir_setup_dialog import StirSetupDialog
from pet_projection_data_visualization.viewmodel import StirSetupViewModel, ViewerViewModel


class FakeService:
    python_version = "3.99"

    def __init__(self, good="/good"):
        self.good = good
        self.saved, self.applied, self.cancelled = [], [], []
        self.running = None  # the path under test
        self.held = False  # the test takes until this is False again

    def initial_path(self):
        return "/start"

    def start_test(self, path):
        self.running = path

    def finished_test(self):
        if self.running is None or self.held:
            return None
        path, self.running = self.running, None
        return self.check(path)

    def check(self, path):
        if path == self.good:
            return StirCheck(True, "STIR imports correctly")
        return StirCheck(False, "built for Python 3.9", version_mismatch=True)

    def cancel_test(self):
        self.cancelled.append(self.running)
        self.running = None

    def save(self, path):
        self.saved.append(path)
        return "/cfg/config.json"

    def apply(self, path, file):
        self.applied.append((path, file))


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def wait_for_test(d: StirSetupDialog) -> None:
    for _ in range(500):
        if not d.setup.testing:
            return
        QtTest.QTest.qWait(10)
    pytest.fail("the test did not end")


DialogAndService = tuple[StirSetupDialog, FakeService]


@pytest.fixture
def dialog(app: QtWidgets.QApplication):
    svc = FakeService()
    d = StirSetupDialog(StirSetupViewModel(svc, "/data/scan.hs"))
    yield d, svc
    d.close()


def test_the_window_explains_and_shows_the_how_to(dialog: DialogAndService):
    d, _ = dialog
    assert "scan.hs" in d.explanation.text() and "couldn't load it" in d.explanation.text()
    assert "conda" in d.how_to.text() and "CMAKE_INSTALL_PREFIX" in d.how_to.text()
    assert d.path_edit.text() == "/start"
    assert [b.text() for b in (d.test_button, d.save_button)] == ["Test", "Save and open"] and d.browse_button.text()


def test_typing_and_test_show_the_result(dialog: DialogAndService):
    d, _ = dialog
    d.path_edit.setText("/bad")
    d.path_edit.textEdited.emit("/bad")  # what typing emits
    assert d.setup.path == "/bad"
    d.test_button.click()
    wait_for_test(d)
    assert "built for Python 3.9" in d.result_label.text()
    d.path_edit.textEdited.emit("/good")
    assert d.result_label.text() == ""
    d.test_button.click()
    wait_for_test(d)
    assert "imports correctly" in d.result_label.text()


@pytest.mark.parametrize("save", [False, True])
def test_the_window_works_while_stir_is_tested(dialog: DialogAndService, save: bool):
    d, svc = dialog
    svc.held = True
    d.show()
    d.setup.set_path("/bad")
    button = d.save_button if save else d.test_button
    changing = (d.test_button, d.save_button, d.browse_button)
    for _ in range(2):  # the second time the result does not change, and has to come back
        svc.held = True
        button.setFocus()
        button.click()
        QtWidgets.QApplication.processEvents()  # it returned at once, and the window goes on
        assert d.result_label.text() == "Testing..." and d.setup.testing
        assert not any(b.isEnabled() for b in changing) and d.cancel_button.isEnabled() and d.path_edit.isEnabled()
        assert d.focusWidget() is d.result_label  # a second Space or Enter must not cancel
        svc.held = False
        wait_for_test(d)
        assert "built for Python 3.9" in d.result_label.text()
        assert all(b.isEnabled() for b in changing) and d.focusWidget() is button


def test_the_focus_stays_where_the_user_moved_it_during_a_test(dialog: DialogAndService):
    d, svc = dialog
    svc.held = True
    d.show()
    d.test_button.setFocus()
    d.test_button.click()
    d.path_edit.setFocus()
    svc.held = False
    wait_for_test(d)
    assert d.focusWidget() is d.path_edit


def test_enter_does_nothing_while_stir_is_tested(dialog: DialogAndService):
    d, svc = dialog
    svc.held = True
    d.show()
    for widget in (d.path_edit, d.test_button):
        widget.setFocus()
        d.test_button.click()
        for _ in range(2):
            QtTest.QTest.keyClick(need(d.focusWidget()), QtCore.Qt.Key.Key_Return)
        assert d.isVisible() and d.setup.testing and svc.cancelled == []
        d.setup.cancel()
        svc.cancelled.clear()


@pytest.mark.parametrize("how", ["button", "escape", "close"])
@pytest.mark.parametrize("save", [False, True])
def test_cancel_stops_the_test_and_closes_the_window(dialog: DialogAndService, how: str, save: bool):
    d, svc = dialog
    d.show()
    d.setup.set_path("/good")
    svc.held = True
    (d.save_button if save else d.test_button).click()
    if how == "button":
        d.cancel_button.click()
    elif how == "escape":
        QtTest.QTest.keyClick(d, QtCore.Qt.Key.Key_Escape)
    else:
        d.close()
    assert svc.cancelled == ["/good"] and not d.isVisible()
    svc.held = False
    QtTest.QTest.qWait(150)
    assert svc.saved == [] and d.result() == QtWidgets.QDialog.DialogCode.Rejected


def test_typing_stops_the_test(dialog: DialogAndService):
    d, svc = dialog
    svc.held = True
    d.show()
    d.save_button.click()
    QtTest.QTest.keyClicks(d.path_edit, "x")
    assert svc.cancelled == ["/start"] and d.result_label.text() == "" and d.save_button.isEnabled()


def test_the_window_shows_testing_from_the_view_model_alone(dialog: DialogAndService):
    d, _ = dialog
    d.setup.testing = True
    assert d.result_label.text() == "Testing..."
    d.setup.testing = False
    assert d.result_label.text() == ""


def test_save_with_a_bad_path_keeps_the_window_open(dialog: DialogAndService):
    d, svc = dialog
    d.show()
    d.setup.set_path("/bad")
    assert d.path_edit.text() == "/bad"
    d.save_button.click()
    wait_for_test(d)
    assert d.isVisible() and svc.saved == [] and "Not saved" in d.result_label.text()


def test_save_with_a_good_path_closes_the_window(dialog: DialogAndService):
    d, svc = dialog
    d.show()
    d.setup.set_path("/good")
    d.save_button.click()
    wait_for_test(d)
    assert d.result() == QtWidgets.QDialog.DialogCode.Accepted and svc.saved == ["/good"]
    assert not d.save_button.isEnabled()


def test_save_after_a_good_test_closes_the_window(dialog: DialogAndService):
    d, svc = dialog
    d.show()
    d.setup.set_path("/good")
    d.test_button.click()
    wait_for_test(d)
    d.save_button.click()
    assert d.result() == QtWidgets.QDialog.DialogCode.Accepted and svc.saved == ["/good"] and not d.isVisible()


def test_the_focus_stays_on_save_when_the_choice_cannot_be_stored(
    dialog: DialogAndService, monkeypatch: pytest.MonkeyPatch
):
    d, svc = dialog

    def refuse(_path: str) -> str:
        raise PermissionError("read-only")

    monkeypatch.setattr(svc, "save", refuse)
    d.show()
    d.setup.set_path("/good")
    d.test_button.click()
    wait_for_test(d)
    d.save_button.setFocus()
    d.save_button.click()  # without a second test
    assert "read-only" in d.result_label.text() and d.isVisible() and d.focusWidget() is d.save_button


def test_enter_in_the_path_box_saves(dialog: DialogAndService, monkeypatch: pytest.MonkeyPatch):
    d, svc = dialog
    browsed: list[bool] = []
    monkeypatch.setattr(
        stir_setup_dialog.QtWidgets.QFileDialog,
        "getExistingDirectory",
        staticmethod(lambda *_a, **_k: browsed.append(True) or ""),
    )
    d.show()
    d.activateWindow()
    QtWidgets.QApplication.processEvents()
    d.browse_button.setFocus()
    QtTest.QTest.keyClick(d.browse_button, QtCore.Qt.Key.Key_Return)
    assert browsed == [True] and svc.saved == []  # Enter presses a button that has the focus

    assert d.path_edit.accessibleName()
    d.path_edit.setFocus()
    d.path_edit.selectAll()
    QtTest.QTest.keyClicks(d.path_edit, "/good")
    QtTest.QTest.keyClick(d.path_edit, QtCore.Qt.Key.Key_Return)
    wait_for_test(d)
    assert browsed == [True] and svc.saved == ["/good"] and not d.isVisible()


def test_browse_puts_the_chosen_folder_in_the_box(dialog: DialogAndService, monkeypatch):
    d, _ = dialog
    monkeypatch.setattr(
        stir_setup_dialog.QtWidgets.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: "/chosen")
    )
    d.browse_button.click()
    assert d.path_edit.text() == "/chosen" and d.setup.path == "/chosen"
    monkeypatch.setattr(
        stir_setup_dialog.QtWidgets.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: "")
    )  # cancelled
    d.browse_button.click()
    assert d.setup.path == "/chosen"


def test_no_text_is_cut_off(dialog: DialogAndService):
    d, _ = dialog
    d.show()
    QtWidgets.QApplication.processEvents()
    d.setup.set_path("/bad")
    d.test_button.click()
    wait_for_test(d)
    QtWidgets.QApplication.processEvents()
    for label in (d.explanation, d.how_to, d.result_label):
        assert label.height() >= label.heightForWidth(label.width())


def test_long_names_are_not_cut_off(app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch):
    name, folder = "scan_" * 47 + ".hs", "/" + "x" * 200
    svc = FakeService()
    monkeypatch.setattr(svc, "check", lambda _path: StirCheck(False, f"This folder doesn't exist: {folder}"))
    d = StirSetupDialog(StirSetupViewModel(svc, f"/data/{name}"))
    try:
        d.show()
        d.test_button.click()
        wait_for_test(d)
        QtWidgets.QApplication.processEvents()
        for label, long_text in ((d.explanation, name), (d.result_label, folder)):
            assert long_text in label.text().replace("\u200b", "")
            flags = QtCore.Qt.TextFlag.TextWordWrap
            text = label.fontMetrics().boundingRect(0, 0, label.width(), 10_000, flags, label.text())
            assert text.width() <= label.width() and text.height() <= label.height()
        assert d.width() == d.minimumWidth()
        d.result_label.setFocus()
        for key in (QtCore.Qt.Key.Key_A, QtCore.Qt.Key.Key_C):
            QtTest.QTest.keyClick(d.result_label, key, QtCore.Qt.KeyboardModifier.ControlModifier)
        assert folder in QtWidgets.QApplication.clipboard().text()  # without the invisible breaks
    finally:
        d.close()


# ---- the main window opens it ---------------------------------------------------------------
class RecordingDialog:
    """Stands in for the modal dialog: records what it was given and 'saves' a path."""

    shown: ClassVar[list[str]] = []
    save_path = None

    def __init__(self, setup, parent=None):
        self.setup = setup
        RecordingDialog.shown.append(setup.file)

    def exec(self):
        if RecordingDialog.save_path:  # saves once, then behaves like Cancel
            self.setup.set_path(RecordingDialog.save_path)
            RecordingDialog.save_path = None
            self.setup.save()
            self.setup.poll()
        return 0


Harness = tuple[window_module.ViewerWindow, ViewerViewModel, FakeService, Path]


@pytest.fixture
def harness(app: QtWidgets.QApplication, monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "stir", None)  # makes `import stir` fail
    monkeypatch.delenv("STIR_PYTHON_PATH", raising=False)
    monkeypatch.setattr(window_module, "StirSetupDialog", RecordingDialog)
    RecordingDialog.shown, RecordingDialog.save_path = [], None
    svc = FakeService()
    vm = ViewerViewModel(lambda obj: make_source(obj), stir_setup=svc)
    win = window_module.ViewerWindow(vm)
    yield win, vm, svc, tmp_path
    QtWidgets.QApplication.processEvents()  # nothing scheduled may leak into the next test
    win.close()


def test_the_window_opens_the_setup_for_a_hs_file_without_stir(harness: Harness):
    _win, vm, svc, tmp = harness
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    vm.load(str(tmp / "scan.hs"))
    assert RecordingDialog.shown == []  # not from inside the load command
    QtWidgets.QApplication.processEvents()
    assert RecordingDialog.shown == [str(tmp / "scan.hs")]
    assert vm.stir_setup_file is None and svc.applied == []  # cancelled: nothing applied


def test_the_window_never_opens_the_setup_for_numpy_files(harness: Harness):
    _win, vm, _, tmp = harness
    np.save(tmp / "x.npy", np.zeros((4, 3, 5), dtype=np.float32))
    vm.load(str(tmp / "x.npy"))
    QtWidgets.QApplication.processEvents()
    assert RecordingDialog.shown == [] and vm.loaded


def test_save_in_the_setup_applies_the_path_and_retries(harness: Harness):
    _win, vm, svc, tmp = harness
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    RecordingDialog.save_path = "/good"
    vm.load(str(tmp / "scan.hs"))
    QtWidgets.QApplication.processEvents()
    assert svc.saved == ["/good"] and svc.applied == [("/good", str(tmp / "scan.hs"))]
    # the fake service does not make stir importable, so the retry fails and asks again (once per failure)
    QtWidgets.QApplication.processEvents()
    assert RecordingDialog.shown == [str(tmp / "scan.hs")] * 2
    QtWidgets.QApplication.processEvents()
    assert len(RecordingDialog.shown) == 2 and vm.stir_setup_file is None  # cancelled the second time


def test_two_failures_before_the_event_loop_open_one_window(harness: Harness):
    _win, vm, _, tmp = harness
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    vm.load(str(tmp / "scan.hs"))
    vm.load(str(tmp / "scan.hs"))
    QtWidgets.QApplication.processEvents()
    assert len(RecordingDialog.shown) == 1


def test_no_setup_opens_once_the_window_is_closed(harness: Harness):
    win, vm, svc, tmp = harness
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    win.show()
    vm.load(str(tmp / "scan.hs"))
    win.close()  # before the event loop ran
    QtWidgets.QApplication.processEvents()
    vm.load(str(tmp / "scan.hs"))  # by a program that goes on with the closed window
    QtWidgets.QApplication.processEvents()
    win.show()  # it does not come back: the error banner says to open the file again
    QtWidgets.QApplication.processEvents()
    assert RecordingDialog.shown == [] and svc.applied == [] and vm.stir_setup_file is None
    assert "Open the file again" in (vm.error or "")
    vm.load(str(tmp / "scan.hs"))
    QtWidgets.QApplication.processEvents()
    assert RecordingDialog.shown == [str(tmp / "scan.hs")]


def test_a_test_ends_with_a_setup_window_that_qt_ended(harness: Harness, monkeypatch: pytest.MonkeyPatch):
    _win, vm, svc, tmp = harness

    class EndedDialog(RecordingDialog):
        def exec(self):  # as after QApplication.exit(): no "finished" signal
            svc.held = True
            self.setup.test()
            return 0

    monkeypatch.setattr(window_module, "StirSetupDialog", EndedDialog)
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    vm.load(str(tmp / "scan.hs"))
    QtWidgets.QApplication.processEvents()
    assert svc.cancelled == ["/start"]


def test_closing_the_window_cancels_the_open_setup(
    app: QtWidgets.QApplication, harness: Harness, monkeypatch: pytest.MonkeyPatch
):
    win, vm, svc, tmp = harness
    # An earlier test that closed the last window may have left Qt's request to quit, which ends every later exec()
    # at once. Only a run of the application's own loop clears it.
    QtCore.QTimer.singleShot(0, lambda: app.exit(0))
    app.exec()
    opened: list[StirSetupDialog] = []
    gave_up: list[bool] = []

    class RealDialog(StirSetupDialog):
        def exec(self) -> int:
            opened.append(self)
            QtCore.QTimer.singleShot(0, win.close)
            QtCore.QTimer.singleShot(5000, self, lambda: (gave_up.append(True), self.reject()))  # do not hang
            return super().exec()

    monkeypatch.setattr(window_module, "StirSetupDialog", RealDialog)
    (tmp / "scan.hs").write_text("", encoding="utf-8")
    win.show()
    vm.load(str(tmp / "scan.hs"))
    QtWidgets.QApplication.processEvents()
    assert len(opened) == 1 and not gave_up and not opened[0].isVisible()
    assert vm.stir_setup_file is None and svc.applied == []
