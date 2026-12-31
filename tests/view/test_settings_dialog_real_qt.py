# SPDX-License-Identifier: Apache-2.0
"""The Settings window (#561): it opens from the rail, the menu and with a key, follows the view model, and goes with
the viewer. Real PySide6 + pyqtgraph, offscreen."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model.dataset import DEFAULT_CACHE_BYTES
from pet_projection_data_visualization.view.colour_maps import colormap
from pet_projection_data_visualization.view.settings_dialog import SettingsDialog
from pet_projection_data_visualization.view.theme import DARK
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import COLORMAPS, ImageType, ViewerViewModel


@pytest.fixture
def win():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    vm = ViewerViewModel(as_is)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _open(win: ViewerWindow) -> SettingsDialog:
    win.act_settings.trigger()
    QtWidgets.QApplication.processEvents()
    return need(win.settings_dialog)


def _choose(combo, value: object) -> None:
    index = combo.options.index_of(value)
    combo._combo.setCurrentIndex(index)
    combo._combo.activated.emit(index)  # as a click on the entry


def test_the_rail_and_the_menu_open_one_window(win: ViewerWindow):
    win.rail.open("settings")
    win.settings_button.click()
    dialog = need(win.settings_dialog)
    assert dialog.isVisible() and not dialog.isModal() and win.rail.open_flyout is None
    assert _open(win) is dialog
    assert win.act_settings.shortcut().toString() == "Ctrl+,"


def test_each_control_makes_its_choice_and_follows_the_view_model(win: ViewerWindow):
    dialog, vm, pane = _open(win), win.vm, win.vm.pane
    dialog.first_image._buttons[1].click()
    assert pane.first_image is ImageType.VIEWGRAM and pane.slice_mode is ImageType.SINOGRAM
    _choose(dialog.cache, 16 << 30)  # more than 32 bits
    assert vm.cache_bytes == 16 << 30
    _choose(dialog.cache, None)
    assert vm.cache_bytes is None
    _choose(dialog.colormap, "magma")
    assert pane.colormap == "magma" and win.cmap_control.choice() == "magma"
    dialog.reverse.click()
    assert pane.reverse_colours and win.reverse_switch.isChecked()
    dialog.reopen.click()
    assert not vm.reopen_at_start
    win.cmap_control.choiceChanged.emit("grey")
    assert dialog.colormap.choice() == "grey"


def test_the_theme_is_the_same_choice_as_in_the_top_bar(win: ViewerWindow):
    dialog = _open(win)
    dialog.theme._buttons[1].click()
    assert win.palette_tokens.name == "light" and win.act_light.isChecked()
    win.set_palette(DARK)
    assert dialog.theme.choice() == "dark"


def test_clear_and_defaults(win: ViewerWindow):
    dialog, vm = _open(win), win.vm
    assert not dialog.clear_button.isEnabled()
    vm.recent_files = ("/d/a.hs",)
    assert dialog.clear_button.isEnabled()
    dialog.clear_button.click()
    assert vm.recent_files == () and not win.recent_buttons
    dialog.theme._buttons[1].click()
    _choose(dialog.colormap, "magma")
    _choose(dialog.cache, None)
    dialog.defaults_button.click()
    assert win.palette_tokens is DARK and dialog.colormap.choice() == COLORMAPS[0]
    assert dialog.cache.choice() == vm.cache_bytes == DEFAULT_CACHE_BYTES


def test_a_closed_window_leaves_nothing_behind(win: ViewerWindow):
    dialog = _open(win)
    gone: list[bool] = []
    dialog.destroyed.connect(lambda: gone.append(True))
    dialog.close_button.click()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert win.settings_dialog is None and gone
    win.vm.pane.set_colormap("magma")  # nothing deleted is painted
    win.vm.set_reopen_at_start(False)
    dialog = _open(win)
    assert dialog.colormap.choice() == "magma" and not dialog.reopen.isChecked()
    win.close()
    assert win.settings_dialog is None and not dialog.isVisible()


@pytest.mark.parametrize("name", COLORMAPS)
def test_reversed_colours_run_the_other_way_and_leave_the_map_alone(name: str):
    forwards = colormap(name).getLookupTable(nPts=256)
    np.testing.assert_allclose(colormap(name, reverse=True).getLookupTable(nPts=256), forwards[::-1], atol=1)
    np.testing.assert_array_equal(colormap(name).getLookupTable(nPts=256), forwards)


@pytest.mark.parametrize(("given", "used"), [("saved", 512 << 20), (3 << 20, 3 << 20), (None, None)])
def test_the_program_uses_the_chosen_cache_size_unless_one_is_given(tmp_path, given, used):
    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.view.window import KEY_STATE

    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    settings = QtCore.QSettings(str(tmp_path / "viewer.ini"), QtCore.QSettings.Format.IniFormat)
    settings.setValue(KEY_STATE, '{"cache_bytes": 536870912}')
    vm, window = build(settings=settings, cache_bytes=given)
    assert vm.cache_bytes == used
    window.close()  # saves
    assert '"cache_bytes": 536870912' in str(settings.value(KEY_STATE))
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
