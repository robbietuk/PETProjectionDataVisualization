# SPDX-License-Identifier: Apache-2.0
"""The pop-up about a header that does not match its data, with real PySide6, offscreen."""

import dataclasses
import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import HeaderGuess, HeaderReport
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(app: QtWidgets.QApplication):
    win = ViewerWindow(ViewerViewModel(as_is))
    yield win
    win.vm.dismiss_load_warning()
    win.close()
    app.processEvents()


def incomplete():
    source = small_demo()
    source.info = dataclasses.replace(source.info, header=HeaderReport((HeaderGuess("number format", "float"),)))
    return source


def test_the_pop_up_shows_the_warning_and_closing_it_dismisses_it(window: ViewerWindow):
    window.vm.load(incomplete())
    assert window.load_warning_box is None  # not from inside the load command
    QtWidgets.QApplication.processEvents()
    box = need(window.load_warning_box)
    assert box.isVisible() and "number format" in box.informativeText() and window.vm.loaded
    box.accept()
    assert window.vm.load_warning == "" and window.load_warning_box is None
    window.vm.load(incomplete())
    QtWidgets.QApplication.processEvents()
    assert need(window.load_warning_box).isVisible()


def test_a_good_file_opens_none_and_closes_the_one_about_the_previous_file(window: ViewerWindow):
    window.vm.load(incomplete())
    QtWidgets.QApplication.processEvents()
    assert window.load_warning_box is not None
    window.vm.load(small_demo())
    QtWidgets.QApplication.processEvents()
    assert window.load_warning_box is None
    window.vm.load(incomplete())
    window.vm.load(small_demo())  # before the event loop ran
    QtWidgets.QApplication.processEvents()
    assert window.load_warning_box is None
