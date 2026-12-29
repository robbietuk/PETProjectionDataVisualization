# SPDX-License-Identifier: Apache-2.0
"""The controls for updates in the real window: the icon in the top bar, its panel and the settings."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import FakeUpdateService, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.view.update_icon import IconLook
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import UpdatesViewModel, ViewerViewModel

LEFT = QtCore.Qt.MouseButton.LeftButton


@pytest.fixture
def service():
    return FakeUpdateService()


@pytest.fixture
def window(service: FakeUpdateService, tmp_path):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    settings = QtCore.QSettings(str(tmp_path / "viewer.ini"), QtCore.QSettings.Format.IniFormat)
    vm = ViewerViewModel(as_is, updates=UpdatesViewModel("2026.12.0", service, installed_app=True))
    win = ViewerWindow(vm, settings=settings)
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_the_icon_opens_a_panel_that_a_click_elsewhere_puts_away(window: ViewerWindow):
    icon, panel = window.updates.icon, window.updates.panel
    assert not icon.isVisible()
    window.vm.updates.check_after_start()
    assert icon.isVisible() and not panel.isVisible()
    QtTest.QTest.mouseClick(icon, LEFT)
    assert panel.isVisible() and not panel.progress.isVisible() and not panel.install_button.isVisible()
    assert window.rect().contains(panel.geometry()) and panel.y() > icon.mapTo(window, icon.rect().topLeft()).y()
    QtTest.QTest.mouseClick(panel.message, LEFT)
    assert panel.isVisible()
    QtTest.QTest.mouseClick(window.pages, LEFT)
    assert not panel.isVisible() and icon.isVisible()
    QtTest.QTest.mouseClick(icon, LEFT)
    QtTest.QTest.mouseClick(icon, LEFT)
    assert not panel.isVisible()  # the icon closes it too
    QtTest.QTest.mouseClick(icon, LEFT)
    QtTest.QTest.mouseClick(panel.later_button, LEFT)
    assert not panel.isVisible()
    QtTest.QTest.mouseClick(icon, LEFT)
    QtTest.QTest.keyClick(window, QtCore.Qt.Key.Key_Escape)
    assert not panel.isVisible() and window.isVisible()


def test_the_download_shows_on_the_icon_and_install_closes_the_window(window: ViewerWindow, service: FakeUpdateService):
    icon, panel = window.updates.icon, window.updates.panel
    window.vm.updates.check()
    QtTest.QTest.mouseClick(panel.download_button, LEFT)
    service.progress(1, 4)
    assert panel.progress.isVisible() and panel.progress.value() == 25 and panel.cancel_button.isVisible()
    QtTest.QTest.mouseClick(window.pages, LEFT)
    service.progress(2, 4)
    assert not panel.isVisible() and icon.look is IconLook.PROGRESS and icon.percent == 50
    icon.grab()
    service.done(None)
    assert panel.isVisible() and icon.look is IconLook.READY
    closed: list[bool] = []
    window.closed.connect(lambda: closed.append(True))
    QtTest.QTest.mouseClick(panel.install_button, LEFT)
    QtWidgets.QApplication.processEvents()
    assert closed and not window.isVisible() and service.started == 1 and service.cancelled == 0


def test_the_panel_can_be_used_with_the_keyboard(window: ViewerWindow):
    window.vm.updates.check()
    panel = window.updates.panel
    panel.later_button.setFocus()
    QtTest.QTest.keyClick(panel.later_button, QtCore.Qt.Key.Key_Space)
    focus = window.focusWidget()
    assert not panel.isVisible() and (focus is None or not panel.isAncestorOf(focus))


def _hold(widget: QtWidgets.QWidget, key: QtCore.Qt.Key, text: str = "") -> None:
    """A press, and its repeats while the key stays down (QTest cannot send those)."""
    none = QtCore.Qt.KeyboardModifier.NoModifier
    for i in range(4):
        press = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, none, text, i > 0)
        QtWidgets.QApplication.sendEvent(widget.window().focusWidget() or widget, press)  # the focus can move


def test_holding_space_on_a_button_of_the_panel_presses_only_that_button(window: ViewerWindow):
    window.vm.load(small_demo())
    window.vm.updates.check()
    panel = window.updates.panel
    panel.later_button.setFocus()
    _hold(panel.later_button, QtCore.Qt.Key.Key_Space, " ")
    assert not panel.isVisible() and not window.vm.pane.playing  # the focus is on the window's content by then


def test_holding_esc_closes_the_panel_and_nothing_else(window: ViewerWindow):
    window.vm.load(small_demo())
    window.vm.pane.toggle_freeze()
    window.rail.open("settings")
    window.vm.updates.check()
    panel = window.updates.panel
    assert panel.isVisible()
    panel.later_button.setFocus()
    _hold(panel.later_button, QtCore.Qt.Key.Key_Escape)
    assert not panel.isVisible() and window.rail.open_flyout == "settings"
    assert window.vm.pane.frozen_at is not None


def test_esc_gives_up_a_typed_number_before_it_closes_the_panel(window: ViewerWindow):
    """The panel opens by itself when a download is done, also while a number is being typed."""
    window.vm.load(small_demo())
    high = window.level_edits["high"]
    shown = high.text()
    high.setFocus()
    high.selectAll()
    QtTest.QTest.keyClicks(high, "25")
    window.vm.updates.check()
    panel = window.updates.panel
    assert panel.isVisible() and high.text() == "25"
    QtTest.QTest.keyClick(high, QtCore.Qt.Key.Key_Escape)
    assert high.text() == shown and panel.isVisible()
    QtTest.QTest.keyClick(high, QtCore.Qt.Key.Key_Escape)
    assert not panel.isVisible()


def test_closing_the_window_ends_the_download(window: ViewerWindow, service: FakeUpdateService):
    window.vm.updates.check()
    window.vm.updates.download()
    window.close()
    assert service.cancelled == 1 and not window.updates.panel.isVisible()


def test_the_check_at_the_start_can_be_switched_off(window: ViewerWindow, service: FakeUpdateService):
    window.updates.start_switch.click()
    window.close()
    settings = need(window._settings)
    again = ViewerViewModel(as_is, updates=UpdatesViewModel("2026.12.0", service, installed_app=True))
    second = ViewerWindow(again, settings=settings)
    assert not second.updates.start_switch.isChecked()
    again.updates.check_after_start()
    assert service.asked == 0
    second.updates.check_button.click()
    assert service.asked == 1 and "2027.1.0" in second.updates.status.text()
    second.close()
    second.deleteLater()


def test_without_a_way_to_check_there_is_no_section():
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    win = ViewerWindow(ViewerViewModel(as_is))
    assert win.updates.check_button.parentWidget() is None
    win.deleteLater()
