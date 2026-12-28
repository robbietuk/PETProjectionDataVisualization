# SPDX-License-Identifier: Apache-2.0
"""The names of the keys in the help, and the hints that name a key: made from the keys that are bound (#154)."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from fakes import non_tof_source
from helpers import as_is
from pet_projection_data_visualization.view.keys import key_name, keys_text
from pet_projection_data_visualization.view.scanner_view import TIP
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel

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
