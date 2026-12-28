# SPDX-License-Identifier: Apache-2.0
"""The pop-up about a file that does not match its header, with real PySide6, offscreen."""

import dataclasses
import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import HeaderGuess, HeaderReport
from pet_projection_data_visualization.view.load_message_dialog import LoadMessageDialog
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LoadMessage, ViewerViewModel


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(app: QtWidgets.QApplication):
    win = ViewerWindow(ViewerViewModel(as_is))
    yield win
    win.vm.dismiss_load_message()
    win.close()
    app.processEvents()


def incomplete():
    source = small_demo()
    source.info = dataclasses.replace(source.info, header=HeaderReport((HeaderGuess("number format", "float"),)))
    return source


def test_the_pop_up_shows_the_warning_and_closing_it_dismisses_it(window: ViewerWindow):
    window.vm.load(incomplete())
    assert window.load_message_dialog is None  # not from inside the load command
    QtWidgets.QApplication.processEvents()
    box = need(window.load_message_dialog)
    assert box.isVisible() and "opened with warnings" in box.heading.text() and window.vm.loaded
    box.accept()
    assert window.vm.load_message is None and window.load_message_dialog is None
    window.vm.load(incomplete())
    QtWidgets.QApplication.processEvents()
    assert need(window.load_message_dialog).isVisible()


def test_a_good_file_opens_none_and_closes_the_one_about_the_previous_file(window: ViewerWindow):
    window.vm.load(incomplete())
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is not None
    window.vm.load(small_demo())
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is None
    window.vm.load(incomplete())
    window.vm.load(small_demo())  # before the event loop ran
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is None


def test_enter_in_the_path_box_closes_the_pop_up_and_does_not_open_the_log(
    app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
):
    opened: list[object] = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", staticmethod(opened.append))
    box = LoadMessageDialog(LoadMessage("Opened with warnings", "/scans/a.hs", "/logs/viewer.log", ""))
    box.show()
    box.activateWindow()
    app.processEvents()
    assert box.path_box.accessibleName()
    box.path_box.setFocus()
    QtTest.QTest.keyClick(box.path_box, QtCore.Qt.Key.Key_Return)
    assert opened == [] and box.result() == QtWidgets.QDialog.DialogCode.Accepted


def test_no_pop_up_opens_once_the_window_is_closed(window: ViewerWindow):
    window.show()
    window.vm.load(incomplete())
    window.close()  # before the event loop ran
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is None
    window.vm.load(incomplete())  # by a program that goes on with the closed window
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is None
    window.show()  # nobody has seen the message yet
    QtWidgets.QApplication.processEvents()
    assert need(window.load_message_dialog).isVisible()


def test_closing_the_window_closes_its_pop_up(window: ViewerWindow):
    window.show()
    window.vm.load(incomplete())
    QtWidgets.QApplication.processEvents()
    box = need(window.load_message_dialog)
    window.close()
    assert not box.isVisible() and window.load_message_dialog is None
    window.show()  # it was seen: not again
    QtWidgets.QApplication.processEvents()
    assert window.load_message_dialog is None


def test_a_message_about_a_file_loaded_before_the_window_is_shown_appears(window: ViewerWindow):
    window.vm.load(incomplete())
    window.show()
    QtWidgets.QApplication.processEvents()
    assert need(window.load_message_dialog).isVisible()


def test_the_pop_up_shows_the_path_and_opens_the_log(app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch):
    opened: list[str] = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()))
    dialog = LoadMessageDialog(LoadMessage("Error loading data", "/data/scan.hs", "/logs/v.log", "3% short"))
    assert dialog.path_box.text() == "/data/scan.hs" and dialog.path_box.isReadOnly()
    assert dialog.detail.text() == "3% short" and not dialog.detail.isHidden()
    dialog.log_button.click()
    assert opened == ["/logs/v.log"]
    without = LoadMessageDialog(LoadMessage("t", "/data/scan.hs", ""))
    assert without.log_button.isHidden() and without.detail.isHidden()
    dialog.close()
    without.close()


def test_the_tooltips_show_a_tag_in_a_path_as_it_is(app: QtWidgets.QApplication):
    box = LoadMessageDialog(LoadMessage("Error loading data", "/scans/s<b>1</b>.hs", "/logs/<i>v</i>.log"))
    assert "s&lt;b&gt;1" in box.path_box.toolTip() and "&lt;i&gt;v" in box.log_button.toolTip()
    box.close()
