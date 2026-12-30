# SPDX-License-Identifier: Apache-2.0
"""``launch(reopen_last=True)`` opens the last session's data again (#522). Real PySide6, offscreen."""

import os
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets
from PySide6.QtTest import QTest

from helpers import need
from pet_projection_data_visualization import app as app_module
from pet_projection_data_visualization.view.reopening import KEY_OPENING, KEY_SESSION
from pet_projection_data_visualization.view.start_page import ReopenSwitch
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import Camera, ImageType, UpdateStep
from round_trip import check_round_trip, wait_until

CAMERA = Camera(10.0, 20.0, 1.5)


@pytest.fixture(scope="module", autouse=True)
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def scan(tmp_path: Path) -> str:
    path = tmp_path / "scan.npy"
    np.save(path, np.random.default_rng(1).random((6, 8, 10), dtype=np.float32))
    return str(path)


def _session(look: Callable[[ViewerWindow], None], projdata: object = None, **options) -> None:
    """One session of the viewer: ``look`` at its window once its data is there, then close it."""
    options.setdefault("reopen_last", True)
    seen: list[ViewerWindow] = []
    give_up = time.monotonic() + 20

    def run() -> None:
        (window,) = (
            w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, ViewerWindow) and w.isVisible()
        )
        if window.vm.start_hint.startswith("Opening") and not window.vm.loaded and time.monotonic() < give_up:
            QtCore.QTimer.singleShot(20, run)  # a busy computer
            return
        try:
            look(window)
            seen.append(window)
        finally:
            window.close()

    QtCore.QTimer.singleShot(200, run)
    assert app_module.launch(projdata, **options) == 0
    assert seen, "the check of the window failed"


def _go_somewhere(window: ViewerWindow) -> None:
    window.vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    window.vm.pane.set_value("view", 1)
    window.pane.scanner_view.set_camera(CAMERA)


def _is_there(window: ViewerWindow) -> None:
    pane = window.vm.pane
    assert window.vm.loaded and pane.slice_mode is ImageType.VIEWGRAM and pane.dimension("view").value == 1
    assert window.pane.scanner_view.camera == CAMERA
    assert window.pages.currentIndex() == window.PAGE_VIEWER


def _nothing_open(window: ViewerWindow) -> None:
    assert not window.vm.loaded


def test_the_next_start_goes_on_where_the_last_one_closed(scan):
    _session(_go_somewhere, scan)
    _session(_is_there)
    _session(_is_there)  # and again
    assert not app_module.open_settings().contains(KEY_OPENING)


def test_a_given_file_wins_and_a_calling_program_is_left_alone(scan, tmp_path: Path):
    _session(_go_somewhere, scan)
    stored = app_module.open_settings().value(KEY_SESSION)
    _session(_nothing_open, reopen_last=False)
    _session(lambda window: None, demo=True, reopen_last=False)
    assert app_module.open_settings().value(KEY_SESSION) == stored
    other = tmp_path / "other.npy"
    np.save(other, np.ones((3, 4, 5), dtype=np.float32))
    names: list[str] = []
    _session(lambda window: names.append(window.vm.source_label), str(other))
    assert names == ["other.npy"] or names == ["other"]


def test_the_window_shows_before_the_data_is_read(scan, monkeypatch):
    _session(_go_somewhere, scan)
    seen: list[tuple[bool, str, bool]] = []
    settings_file = Path(app_module.open_settings().fileName())
    real = app_module.make_source

    def make_source(obj, stir_path):
        (window,) = (
            w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, ViewerWindow) and w.isVisible()
        )
        on_disk = settings_file.read_text(encoding="utf8")  # not through QSettings, which would write it first
        marked = KEY_OPENING.rpartition("/")[2] in on_disk
        seen.append((window.empty.isVisible(), window.empty.hint_label.text().replace("\u200b", ""), marked))
        return real(obj, stir_path)

    monkeypatch.setattr(app_module, "make_source", make_source)
    _session(_is_there)
    ((shown, hint, marked),) = seen
    assert shown and hint.startswith("Opening scan") and marked


def test_after_a_crash_while_opening_the_file_is_offered_until_it_opens(scan):
    _session(_go_somewhere, scan)
    settings = app_module.open_settings()
    settings.setValue(KEY_OPENING, True)
    settings.sync()

    def offered(window: ViewerWindow) -> None:
        assert not window.vm.loaded and window.empty.reopen_button.isVisible()

    _session(offered)
    _session(offered)  # still, after closing without opening it

    def ask(window: ViewerWindow) -> None:
        window.empty.reopen_button.click()
        _is_there(window)

    _session(ask)
    _session(_is_there)


def test_the_mark_ends_while_the_window_is_open(scan, monkeypatch):
    from pet_projection_data_visualization.view import reopening

    monkeypatch.setattr(reopening, "SETTLED_MS", 10)
    _session(_go_somewhere, scan)

    def no_mark(window: ViewerWindow) -> None:
        _is_there(window)
        wait_until(lambda: not app_module.open_settings().contains(KEY_OPENING))
        assert window.isVisible()

    _session(no_mark)


def test_a_file_that_has_gone(scan):
    _session(_go_somewhere, scan)
    Path(scan).rename(scan + ".away")

    def says_so(window: ViewerWindow) -> None:
        assert "is not there now" in window.empty.hint_label.text() and window.empty.reopen_button.isVisible()

    _session(says_so)
    Path(scan + ".away").rename(scan)
    _session(_is_there)


def test_the_switch_and_a_restart(scan):
    _session(_go_somewhere, scan)

    def switch_off(window: ViewerWindow) -> None:
        (switch,) = window.findChildren(ReopenSwitch)
        assert switch.isChecked()
        switch.click()

    _session(switch_off)

    def offered(window: ViewerWindow) -> None:
        (switch,) = window.findChildren(ReopenSwitch)
        assert not switch.isChecked() and not window.vm.loaded and window.empty.reopen_button.isVisible()
        window.empty.reopen_button.click()
        window.vm.updates.step = UpdateStep.CLOSE  # the in-app update closes the window

    _session(offered)
    _session(_is_there)  # as an update restarts it
    _session(_nothing_open)


def test_a_level_still_being_typed_when_the_window_closes_is_saved(scan):
    def type_a_level(window: ViewerWindow) -> None:
        window.activateWindow()
        assert QTest.qWaitForWindowActive(window)  # else the box has no focus to lose, and Qt takes no number
        edit = window.level_edits["high"]
        edit.setFocus()
        edit.selectAll()
        QTest.keyClicks(edit, "0.625")

    _session(type_a_level, scan)
    levels: list[tuple[float, float]] = []
    _session(lambda window: levels.append(need(window.vm.pane.levels)))
    assert [high for _low, high in levels] == [0.625]


def test_a_problem_at_the_start_is_still_said_once_the_data_is_open(scan):
    _session(_go_somewhere, scan)

    def said(window: ViewerWindow) -> None:
        _is_there(window)
        assert "STIR did not start." in need(window.vm.error)

    _session(said, start_problem="STIR did not start.")


def test_a_document_that_fails_first_is_not_covered_by_the_last_data(scan, tmp_path: Path, monkeypatch):
    _session(_go_somewhere, scan)
    bad = tmp_path / "bad.npy"
    bad.write_bytes(b"no array")
    real = app_module.SessionKeeper.reopen

    def reopen(self) -> None:
        real(self)
        assert not self._vm.open_documents([str(bad)])  # as macOS asks for it, before the last data is opened

    monkeypatch.setattr(app_module.SessionKeeper, "reopen", reopen)

    def says_so(window: ViewerWindow) -> None:
        wait_until(lambda: window.empty.reopen_button.isVisible())
        assert not window.vm.loaded and "bad.npy" in need(window.vm.error)
        window.empty.reopen_button.click()
        _is_there(window)

    _session(says_so)


def test_a_first_start_offers_nothing():
    def empty(window: ViewerWindow) -> None:
        assert not window.vm.loaded and not window.empty.reopen_button.isVisible()

    _session(empty)


def test_a_document_opened_first_is_not_replaced(scan, tmp_path: Path, monkeypatch):
    _session(_go_somewhere, scan)
    other = tmp_path / "other.npy"
    np.save(other, np.ones((3, 4, 5), dtype=np.float32))
    real = app_module.SessionKeeper.reopen

    def reopen(self) -> None:
        real(self)
        self._vm.load(str(other))

    monkeypatch.setattr(app_module.SessionKeeper, "reopen", reopen)
    paths: list[str] = []
    _session(lambda window: paths.append(window.vm.source_path))
    assert paths == [str(other)]


def test_the_program_started_again_shows_the_same_data_at_the_same_place(tmp_path: Path, monkeypatch):
    """In processes of their own, as a user does it: the file is named from the current folder.
    With STIR files: ``test_real_stir_integration.py``."""
    data = np.random.default_rng(2).random((3, 12, 8, 10), dtype=np.float32)  # TOF bin, view, axial, tangential
    monkeypatch.chdir(tmp_path)
    np.save("scan.npy", data)
    check_round_trip("scan.npy", tmp_path, lambda _segment, view, tof_bin: data[tof_bin, view])
