# SPDX-License-Identifier: Apache-2.0
"""The names of the keys in the help, and the hints that name a key: made from the keys that are bound (#154)."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from fakes import non_tof_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.view.keys import key_name, keys_text
from pet_projection_data_visualization.view.scanner_view import TIP
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LevelMode, ViewerViewModel

Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    w = ViewerWindow(ViewerViewModel(as_is))
    yield w
    w.close()
    w.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


@pytest.mark.parametrize(
    ("key", "name"),
    [
        (Key.Key_Space, "Space"),
        (Key.Key_Escape, "Esc"),
        (Key.Key_PageUp, "Page Up"),
        (Key.Key_PageDown, "Page Down"),
        (Key.Key_L, "L"),
        (Key.Key_Equal, "+"),
    ],
)
def test_key_names(key: QtCore.Qt.Key, name: str):
    assert key_name(key) == name


def test_keys_are_joined_in_their_groups():
    arrows = (Key.Key_Left, Key.Key_Right, Key.Key_Up, Key.Key_Down)
    assert keys_text(arrows, (Key.Key_Plus, Key.Key_Equal, Key.Key_Minus), (Key.Key_Home,)) == "Arrows, + / -, Home"
    assert keys_text(arrows[:2]) == "Left / Right"  # not all four


def test_the_tip_of_the_scanner_view_names_its_keys():
    assert TIP.endswith("Drag or arrows: rotate. Wheel or + / -: zoom. Double-click or Home: reset.")


def test_the_status_line_says_how_to_release_frozen_profiles(win: ViewerWindow):
    assert win.statusBar().currentMessage() == "Open a file or load the demo data"
    win.vm.load(non_tof_source())  # no TOF plot, whose title says it too
    pane = win.vm.pane
    pane.toggle_freeze()
    assert win.statusBar().currentMessage() == pane.frozen_text + " (click again or press Esc to release)"
    QtWidgets.QApplication.sendEvent(win, QtGui.QStatusTipEvent(""))  # as the menu does under the mouse
    assert win.statusBar().currentMessage().endswith("to release)")
    pane.release_freeze()
    assert win.statusBar().currentMessage() == "Profiles follow the cursor"
    pane.toggle_freeze()
    win.vm.load(non_tof_source())
    assert win.statusBar().currentMessage() == win.vm.status and "release" not in win.vm.status


def _hold(widget: QtWidgets.QWidget, key: QtCore.Qt.Key, text: str = "", events: int = 4) -> None:
    """A press, and its repeats while the key stays down (QTest cannot send those)."""
    none = QtCore.Qt.KeyboardModifier.NoModifier
    for i in range(events):
        press = QtGui.QKeyEvent(QtCore.QEvent.Type.KeyPress, key, none, text, i > 0)
        QtWidgets.QApplication.sendEvent(widget, press)
    QtWidgets.QApplication.sendEvent(widget, QtGui.QKeyEvent(QtCore.QEvent.Type.KeyRelease, key, none, text))


@pytest.fixture
def shown(win: ViewerWindow):
    win.show()
    assert win.vm.load(small_demo())
    win.activateWindow()
    QtWidgets.QApplication.processEvents()
    win.pages.setFocus()
    yield win
    win._timer.stop()


def test_holding_a_key_that_switches_acts_once(shown: ViewerWindow):
    pane = shown.vm.pane
    _hold(shown.pages, Key.Key_Space, " ")
    assert pane.playing
    shown._timer.stop()
    _hold(shown.pages, Key.Key_L, "l")
    assert pane.level_mode is LevelMode.LOCKED
    _hold(shown.pages, Key.Key_F, "f")
    assert pane.frozen_at is not None
    _hold(shown.pages, Key.Key_T, "t")
    assert pane.collapse_tof
    shown.rail.open("display")
    _hold(shown.pages, Key.Key_Escape)
    assert shown.rail.open_flyout is None and pane.frozen_at is not None  # only the first of what Esc does


def test_holding_a_step_key_goes_on(shown: ViewerWindow):
    pane = shown.vm.pane
    pane.set_value("axial", 0)
    _hold(shown.pages, Key.Key_Right, events=3)
    shown._run_waiting_steps()
    assert need(pane._selection).get("axial") == 3
    pane.set_value("segment", -1)
    _hold(shown.pages, Key.Key_PageUp, events=2)
    shown._run_waiting_steps()
    assert need(pane._selection).get("segment") == 1


@pytest.mark.parametrize(("key", "text"), [(Key.Key_Space, " "), (Key.Key_L, "l"), (Key.Key_F, "f"), (Key.Key_T, "t")])
def test_a_key_held_in_a_text_field_is_typed_again_and_again(shown: ViewerWindow, key: QtCore.Qt.Key, text: str):
    shown.rail.open("data")
    shown.path_edit.setFocus()
    shown.path_edit.clear()
    _hold(shown.path_edit, key, text)
    assert shown.path_edit.text() == 4 * text
