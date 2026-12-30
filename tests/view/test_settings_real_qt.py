# SPDX-License-Identifier: Apache-2.0
"""The window remembers its settings between sessions (#36, phase 6): window and panel sizes, theme,
recent files and the pane's choices, in a QSettings INI file. Real PySide6, offscreen."""

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions
from pet_projection_data_visualization.view.pane import ProjectionDataPane
from pet_projection_data_visualization.view.scanner_view import MIN_HEIGHT
from pet_projection_data_visualization.view.theme import DARK, GAP, LIGHT
from pet_projection_data_visualization.view.window import KEY_PLOT_COLUMN, KEY_STATE, ViewerWindow, saved_theme
from pet_projection_data_visualization.viewmodel import LineMode, ViewerViewModel


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def ini(tmp_path):
    return str(tmp_path / "viewer.ini")


def _dispose(win: ViewerWindow):
    """Close (which saves) and delete now, not at some later test's processEvents()."""
    win._timer.stop()
    win.close()
    win.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _window(ini_path, palette=DARK):
    vm = ViewerViewModel(as_is)
    settings = QtCore.QSettings(ini_path, QtCore.QSettings.Format.IniFormat)
    win = ViewerWindow(vm, palette, settings)
    vm.load(small_demo())
    win.show()
    QtWidgets.QApplication.processEvents()
    return win


def test_a_new_window_starts_where_the_last_one_closed(app: QtWidgets.QApplication, ini, monkeypatch):
    win = _window(ini)
    win.vm.pane.set_colormap("inferno")
    win.vm.pane.set_line_mode(LineMode.FREE)
    win.line_profile_switch.setChecked(False)
    win.set_palette(LIGHT)
    win.vm.recent_files = ("/data/x.hs",)
    win.pane.plot_splitter.setSizes([300, 120])
    QtWidgets.QApplication.processEvents()
    geometry = win.saveGeometry().data()
    panels = [need(win.pane.plot_heights()).data()]
    _dispose(win)  # saves
    settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    assert saved_theme(settings) == "light"

    # Qt fits a restored window to the screen (the offscreen one is small), so check what Qt is given
    restored = []
    monkeypatch.setattr(ViewerWindow, "restoreGeometry", lambda self, g: restored.append(bytes(g)) or True)
    monkeypatch.setattr(ProjectionDataPane, "restore_plot_heights", lambda self, s: restored.append(bytes(s)))
    again = ViewerWindow(ViewerViewModel(as_is), LIGHT, QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat))
    try:
        assert restored == [geometry]
        pane = again.vm.pane
        assert pane.colormap == "inferno" and pane.line_mode is LineMode.FREE and not pane.show_line_profile
        assert again.cmap_control.choice() == "inferno" and not again.line_profile_switch.isChecked()
        assert again.vm.recent_files == ("/data/x.hs",) and again.recent_buttons
        again.vm.load(small_demo())  # the panel sizes come back with the first data set
        QtWidgets.QApplication.processEvents()
        assert restored == [geometry, *panels]
        again.vm.load(small_demo())  # ... once
        QtWidgets.QApplication.processEvents()
        assert len(restored) == 2
    finally:
        _dispose(again)


def test_without_settings_nothing_is_saved(app: QtWidgets.QApplication, ini):
    vm = ViewerViewModel(as_is)
    win = ViewerWindow(vm)
    win.save_settings()  # no QSettings: a no-op
    _dispose(win)
    assert not Path(ini).exists()


def test_a_damaged_settings_file_starts_from_the_defaults(app: QtWidgets.QApplication, ini):
    settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    settings.setValue(KEY_STATE, "{not json")
    settings.setValue("window/theme", "neon")
    settings.setValue("window/geometry", "not bytes")
    settings.sync()
    assert saved_theme(settings) is None
    win = _window(ini)
    try:
        assert win.vm.pane.colormap == "viridis" and win.vm.recent_files == ()
    finally:
        _dispose(win)


def test_launch_uses_the_saved_theme_unless_one_is_given(app: QtWidgets.QApplication, monkeypatch):
    from pet_projection_data_visualization import app as app_module

    settings = app_module.open_settings()  # in the tests' private folder (conftest)
    settings.setValue("window/theme", "light")
    settings.sync()
    themes = []
    real_build = app_module.build

    def build(stir_path, theme, settings, restart_on_save, cache_bytes, log_path):
        themes.append(theme)
        return real_build(stir_path, theme)  # no settings: the test leaves nothing behind

    monkeypatch.setattr(app_module, "build", build)
    monkeypatch.setattr(app_module.QtWidgets.QApplication, "exec", lambda self: 0)
    try:
        assert app_module.launch() == 0 and app_module.launch(theme="dark") == 0
    finally:
        settings.remove("window/theme")
        settings.sync()
    assert themes == ["light", "dark"]


def test_a_session_without_data_keeps_the_saved_plot_heights(app: QtWidgets.QApplication, ini):
    """Review finding: closing before anything was loaded saved the splitter of plots that were never shown."""
    key = KEY_PLOT_COLUMN
    win = _window(ini)
    win.pane.plot_splitter.setSizes([400, 250])
    _dispose(win)
    saved = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat).value(key)
    empty = ViewerWindow(ViewerViewModel(as_is), DARK, QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat))
    empty.show()
    app.processEvents()
    _dispose(empty)
    assert saved is not None and QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat).value(key) == saved


def test_the_scanner_view_choice_is_remembered(app, ini):
    win = _window(ini)
    assert win.scanner_view_switch.isChecked()
    win.scanner_view_switch.setChecked(False)
    _dispose(win)
    again = _window(ini)
    assert not again.scanner_view_switch.isChecked() and again.pane.scanner_dock.isHidden()
    _dispose(again)


def test_plot_heights_of_an_older_version_do_not_bring_back_its_wider_gaps(app, ini):
    win = _window(ini)
    win.pane.plot_splitter.setHandleWidth(16)  # Qt saves it with the heights
    _dispose(win)
    again = _window(ini)
    QtWidgets.QApplication.processEvents()
    assert again.pane.plot_splitter.handleWidth() == GAP
    _dispose(again)


def test_plot_heights_saved_before_the_scanner_view_are_ignored(app, ini):
    """The splitter then had two plots; its state would squash or hide the third card."""
    settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    old = QtWidgets.QSplitter(QtCore.Qt.Orientation.Vertical)
    for _ in range(2):
        old.addWidget(QtWidgets.QLabel("x"))
    settings.setValue("window/plot_column", old.saveState())
    settings.sync()
    win = _window(ini)
    win.resize(1320, 840)  # wide enough for the plot column, whatever the screen
    QtWidgets.QApplication.processEvents()
    assert win.pane.scanner_view.isVisible() and win.pane.scanner_view.height() >= MIN_HEIGHT
    _dispose(win)


def test_settings_are_saved_before_the_stir_setup_may_restart_the_viewer(app: QtWidgets.QApplication, ini, monkeypatch):
    """A restart replaces the process, so the window never closes. The theme in use counts, not the one at the start."""
    from pet_projection_data_visualization import app as app_module

    seen = []
    settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    vm, win = app_module.build(None, "dark", settings, restart_on_save=True)
    assert isinstance(vm._stir_service, StirSetupActions)
    assert vm._stir_service._theme is None  # not passed on: the saved one is used
    win.set_palette(LIGHT)

    def finish() -> bool:
        seen.append(QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat).value("window/theme"))
        return False

    monkeypatch.setattr(vm, "finish_stir_setup", finish)
    monkeypatch.setattr(vm, "open_stir_setup", lambda: None)
    win._show_stir_setup()
    assert seen == []  # nothing asked for the setup
    from pet_projection_data_visualization.view import window as window_module

    monkeypatch.setattr(vm, "open_stir_setup", lambda: SimpleNamespace(cancel=lambda: None, saved_path="/stir"))
    monkeypatch.setattr(window_module, "StirSetupDialog", lambda setup, parent: win)
    monkeypatch.setattr(win, "exec", lambda: 0, raising=False)
    try:
        win._show_stir_setup()
    finally:
        win.set_palette(DARK)
        _dispose(win)
    assert seen == ["light"]


def test_the_config_folder_variable_also_holds_the_viewer_settings(app: QtWidgets.QApplication, monkeypatch, tmp_path):
    from pathlib import Path

    from pet_projection_data_visualization import app as app_module

    folder = tmp_path / "portable"  # made on the first save
    monkeypatch.setenv("PET_PDV_CONFIG_DIR", str(folder))
    settings = app_module.open_settings()
    settings.setValue("window/theme", "light")
    settings.sync()
    assert Path(settings.fileName()) == folder / "viewer.ini" and (folder / "viewer.ini").is_file()
    monkeypatch.delenv("PET_PDV_CONFIG_DIR")
    assert Path(app_module.open_settings().fileName()).name == "viewer.ini"
    assert app_module.open_settings().value("window/theme") is None


def _as_other_viewer(ini: str, code: str) -> None:
    """Change the settings file in another process: here, all ``QSettings`` of one file share what they hold."""
    script = f"""
from PySide6.QtCore import QSettings
s = QSettings({ini!r}, QSettings.Format.IniFormat)
{code}
s.sync()
"""
    subprocess.run([sys.executable, "-c", script], check=True, timeout=60)


def test_closing_keeps_what_another_viewer_saved_meanwhile(app: QtWidgets.QApplication, ini):
    """#325: with two viewers open, the one closed last overwrote the other's recent files and choices."""
    win = _window(ini)
    win.vm.pane.set_fps(12)
    other = ViewerViewModel(as_is)
    other.recent_files = ("/data/other.hs",)
    other.pane.set_colormap("magma")
    _as_other_viewer(ini, f"s.setValue({KEY_STATE!r}, {other.settings_text()!r})\ns.setValue('window/theme', 'light')")
    _dispose(win)
    again = _window(ini)
    try:
        pane = again.vm.pane
        assert again.vm.recent_files == ("/data/other.hs",) and (pane.colormap, pane.fps) == ("magma", 12)
        assert saved_theme(QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)) == "light"
        again.set_palette(LIGHT)
        again.set_palette(DARK)  # opened dark over a saved light theme, as with --theme dark
    finally:
        _dispose(again)
    assert saved_theme(QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)) == "dark"


def test_a_theme_given_at_the_first_start_is_saved_over_another_viewers(app: QtWidgets.QApplication, ini):
    win = _window(ini, LIGHT)  # as with --theme light, and nothing saved yet
    _as_other_viewer(ini, "s.setValue('window/theme', 'dark')")
    _dispose(win)
    assert saved_theme(QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)) == "light"


def test_a_restart_keeps_the_look_of_its_window_and_the_files_of_both(app: QtWidgets.QApplication, ini):
    win = _window(ini)
    other = ViewerViewModel(as_is)
    other.recent_files = ("/data/other.hs",)
    other.pane.set_colormap("magma")
    _as_other_viewer(ini, f"s.setValue({KEY_STATE!r}, {other.settings_text()!r})\ns.setValue('window/theme', 'light')")
    win.save_settings(for_restart=True)
    settings = QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)
    restarted = ViewerViewModel(as_is)
    restarted.restore_settings_text(str(settings.value(KEY_STATE)))
    _dispose(win)
    assert saved_theme(settings) == "dark" and restarted.pane.colormap == "viridis"
    assert restarted.recent_files == ("/data/other.hs",)


def test_cancelling_the_stir_setup_keeps_what_another_viewer_saved(app: QtWidgets.QApplication, ini, monkeypatch):
    from pet_projection_data_visualization.view import window as window_module

    win = _window(ini)
    _as_other_viewer(ini, "s.setValue('window/theme', 'light')")
    monkeypatch.setattr(win.vm, "open_stir_setup", lambda: SimpleNamespace(cancel=lambda: None, saved_path=None))
    monkeypatch.setattr(window_module, "StirSetupDialog", lambda _setup, _parent: SimpleNamespace(exec=lambda: 0))
    win._show_stir_setup()
    _dispose(win)
    assert saved_theme(QtCore.QSettings(ini, QtCore.QSettings.Format.IniFormat)) == "light"
