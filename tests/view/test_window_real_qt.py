# SPDX-License-Identifier: Apache-2.0
"""Real PySide6 + pyqtgraph, offscreen. Skipped where they are not installed."""

import os
import sys

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import non_tof_source, small_demo
from helpers import as_is, lock_global_range, need
from pet_projection_data_visualization.app import write_file
from pet_projection_data_visualization.view import window
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ImageType, LevelMode, LineMode, TofDisplay, ViewerViewModel


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is, file_exists=os.path.exists, write_file=write_file)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_user_edits_flow_into_the_view_model(win: ViewerWindow):
    win.dim_controls["axial"]._spin.setValue(3)
    assert need(win.vm.pane._selection).axial == 3
    win.mode_control._buttons[1].click()
    assert win.vm.pane.slice_mode is ImageType.VIEWGRAM
    win.tof_mode_control._buttons[list(TofDisplay).index(TofDisplay.SUM)].click()
    tof_play = win.dim_controls["tof"].play_button
    assert win.vm.pane.tof_mode is TofDisplay.SUM and not tof_play.isEnabled() and "Sum" in tof_play.toolTip()
    win.dim_controls["segment"].play_button.click()
    assert win.vm.pane.play_axis == "segment"
    win.dim_controls["segment"]._next.click()
    assert need(win.vm.pane._selection).segment == 1
    win.log_switch.setChecked(True)
    assert win.vm.pane.log_display
    win.level_control._buttons[list(LevelMode).index(LevelMode.LOCKED)].click()
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    win.global_button.click()
    lock_global_range(win.vm.pane)  # the rest of it, without the timer
    lo, hi = need(win.vm.pane._dataset).global_range(need(win.vm.pane._selection))
    assert win.vm.pane.level_mode is LevelMode.LOCKED and win.vm.pane.levels == pytest.approx(
        (np.log1p(lo), np.log1p(hi))
    )


def test_view_model_changes_flow_into_the_widgets(win: ViewerWindow):
    vm = win.vm
    vm.pane.set_value("axial", 5)
    assert win.dim_controls["axial"]._spin.value() == 5
    vm.pane.set_slice_mode(ImageType.TANGENTIAL)
    assert win.mode_control.choice() is ImageType.TANGENTIAL
    assert not win.dim_controls["tangential"].isHidden() and win.dim_controls["axial"].isHidden()
    vm.pane.set_tof_mode(TofDisplay.MEAN)
    tof = win.dim_controls["tof"]
    assert win.tof_mode_control.choice() is TofDisplay.MEAN and not tof._spin.isEnabled()
    assert not tof.play_button.isEnabled() and win.tof_mode_control.isEnabled()  # Bin can be chosen again
    assert "Source" in win.info_view.toPlainText()


def test_widget_updates_do_not_echo_back_as_commands(win: ViewerWindow, monkeypatch):
    calls = []
    orig = win.vm.pane.set_value
    monkeypatch.setattr(win.vm.pane, "set_value", lambda *a: (calls.append(a), orig(*a))[1])
    win.vm.pane.set_value("view", 4)
    assert calls == [("view", 4)]  # one command, not a feedback loop


def test_image_is_drawn_with_real_bin_coordinates(win: ViewerWindow):
    rect = win.pane.img.boundingRect()
    assert (rect.width(), rect.height()) == (15.0, 12.0)
    assert need(win.pane.img.image).shape == (12, 15)
    assert win.pane.plot.titleLabel.text.startswith("Sinogram")


def test_playback_timer_follows_the_view_model(win: ViewerWindow):
    assert not win._timer.isActive()
    win.vm.pane.set_playing(True)
    tof_play = win.dim_controls["tof"].play_button
    assert win._timer.isActive() and tof_play.isChecked()
    before = need(win.vm.pane._selection).tof
    win._on_timer()
    assert need(win.vm.pane._selection).tof != before
    win.vm.pane.set_tof_mode(TofDisplay.SUM)
    assert not win._timer.isActive() and not tof_play.isChecked()


def test_closing_the_window_stops_playback(win: ViewerWindow):
    win.show()
    win.vm.pane.set_playing(True)
    assert win._timer.isActive()
    win.close()
    assert not win._timer.isActive() and not win.vm.pane.playing
    win.show()  # a caller may show it again: paused, and it can play
    assert not win._timer.isActive() and not win.dim_controls["tof"].play_button.isChecked()
    win.dim_controls["tof"].play_button.click()
    assert win._timer.isActive()


def test_row_play_buttons_play_one_axis_at_a_time(win: ViewerWindow):
    seg, axial = win.dim_controls["segment"].play_button, win.dim_controls["axial"].play_button
    seg.click()
    assert win._timer.isActive() and seg.isChecked() and not axial.isChecked()
    axial.click()
    assert win.vm.pane.play_axis == "axial" and axial.isChecked() and not seg.isChecked()
    assert win.play_hint.text() == "Space pauses the axial position"
    axial.click()
    assert not win._timer.isActive() and not axial.isChecked()


def test_play_mode_and_speed_controls_in_the_settings_flyout(win: ViewerWindow):
    from pet_projection_data_visualization.viewmodel import PlayMode

    win.play_mode_control._buttons[list(PlayMode).index(PlayMode.BOUNCE)].click()
    assert win.vm.pane.play_mode is PlayMode.BOUNCE
    win.vm.pane.set_play_mode(PlayMode.LOOP)
    assert win.play_mode_control.choice() is PlayMode.LOOP


def test_user_dragging_levels_makes_them_manual_and_applying_levels_does_not_echo(win: ViewerWindow):
    win.pane.hist.setLevels(1.0, 2.0)
    win.pane._on_user_levels()
    assert win.vm.pane.level_mode is LevelMode.LOCKED and win.vm.pane.levels == (1.0, 2.0)
    win.vm.pane.set_value("axial", 2)  # programmatic setLevels must not re-enter set_manual_levels
    assert win.vm.pane.levels == (1.0, 2.0)


def test_non_tof_data_hides_the_tof_controls(win: ViewerWindow):
    win.vm.load(non_tof_source())
    assert win.dim_controls["tof"].isHidden() and not win.tof_mode_control.isVisibleTo(win)
    assert win.pane.tof_dock.isHidden()


def test_load_error_is_shown_in_the_banner_and_can_be_dismissed(app: QtWidgets.QApplication):
    vm = ViewerViewModel(lambda o: (_ for _ in ()).throw(OSError("nope")))
    w = ViewerWindow(vm)
    assert vm.load("x") is False
    assert w.pages.currentIndex() == w.PAGE_EMPTY  # first load failed: still on the empty page
    assert w.banner.isVisibleTo(w)  # ...and the banner is still reachable there
    assert not w.banner.isHidden() and "nope" in w.banner.label.text()
    button = w.banner.findChild(QtWidgets.QPushButton)
    need(button).click()
    assert w.banner.isHidden() and vm.error is None
    w.close()


def test_empty_state_until_data_is_loaded(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is)
    w = ViewerWindow(vm)
    assert w.pages.currentIndex() == w.PAGE_EMPTY
    vm.load(small_demo())
    assert w.pages.currentIndex() == w.PAGE_VIEWER
    assert w.pane.metrics.pairs() and "Sinogram" in w.pane.chips.texts()
    w.close()


def test_theme_switch_restyles_without_losing_state(win: ViewerWindow):
    from pet_projection_data_visualization.view.theme import LIGHT

    win.act_light.setChecked(True)
    assert win.palette_tokens is LIGHT
    assert win.vm.loaded and need(win.pane.img.image).shape == (12, 15)


def test_the_real_histogram_signal_reaches_the_view_model(win: ViewerWindow):
    """Emits pyqtgraph's own signal: guards against a wrong signal name (which would crash on startup)."""
    win.pane.hist.setLevels(1.0, 2.0)
    win.pane.hist.sigLevelChangeFinished.emit(win.pane.hist)
    assert win.vm.pane.level_mode is LevelMode.LOCKED and win.vm.pane.levels == (1.0, 2.0)


def _type_into(edit, text):
    edit.setText(text)
    edit.editingFinished.emit()


@pytest.mark.parametrize("reopen", ["file", "demo"])
def test_path_box_follows_a_reopened_source_after_a_failed_load(app: QtWidgets.QApplication, tmp_path, reopen):
    good, bad = str(tmp_path / "a.npy"), str(tmp_path / "missing.npy")

    def factory(obj):
        if obj == bad:
            raise OSError("no such file")
        return small_demo()

    w = ViewerWindow(ViewerViewModel(factory, demo_factory=small_demo))
    try:

        def open_again() -> bool:
            return w.vm.load(good) if reopen == "file" else w.vm.load_demo()

        assert open_again()
        shown = w.path_edit.text()
        assert shown == (good if reopen == "file" else "")
        w.path_edit.setText(bad)
        w.path_edit.returnPressed.emit()
        assert w.vm.error is not None and w.path_edit.text() == bad  # kept, so that a typo can be corrected
        assert open_again()
        assert w.path_edit.text() == shown
    finally:
        w._timer.stop()
        w.close()
        w.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_typed_level_and_path_controls(win: ViewerWindow, tmp_path):
    import numpy as np

    _type_into(win.level_edits["high"], "123")
    assert win.vm.pane.level_mode is LevelMode.LOCKED and need(win.vm.pane.levels)[1] == 123.0
    _type_into(win.level_edits["high"], "1,000")
    assert need(win.vm.pane.levels)[1] == 1000.0 and win.level_edits["high"].text() == "1000"
    np.save(tmp_path / "a.npy", np.zeros((4, 3, 5), dtype=np.float32))
    win.vm._factory = __import__("pet_projection_data_visualization.sources.loader", fromlist=["x"]).make_source
    win.path_edit.setText(f'  "{tmp_path / "a.npy"}"  ')  # Windows "Copy as path" style
    win._load_typed_path()
    assert need(win.vm.pane._dataset).info.num_views == 4 and win.path_edit.text() == str(tmp_path / "a.npy")


def test_level_edits_handle_tiny_values_and_snap_back_on_rejection(app: QtWidgets.QApplication):
    """Review finding: 6 fixed decimals showed 1e-8-sized data as 0/0, and a rejected bound stayed displayed."""
    import numpy as np

    from pet_projection_data_visualization.sources import ArraySource

    vm = ViewerViewModel(as_is)
    w = ViewerWindow(vm)
    try:
        vm.load(ArraySource({0: np.linspace(1e-9, 5e-8, 4 * 3 * 5, dtype=np.float32).reshape(4, 3, 5)}))
        lo, hi = need(vm.pane.levels)
        assert float(w.level_edits["low"].text()) == pytest.approx(lo, rel=1e-5)
        assert float(w.level_edits["high"].text()) == pytest.approx(hi, rel=1e-5) and hi < 1e-7
        _type_into(w.level_edits["high"], "2.5e-8")
        assert need(vm.pane.levels)[1] == pytest.approx(2.5e-8)
        _type_into(w.level_edits["low"], "1")  # above high: rejected
        assert need(vm.pane.levels)[0] == pytest.approx(lo)
        assert float(w.level_edits["low"].text()) == pytest.approx(lo, rel=1e-5)  # box snapped back
        _type_into(w.level_edits["low"], "not a number")
        assert float(w.level_edits["low"].text()) == pytest.approx(lo, rel=1e-5)
    finally:
        w.close()


def _wait_for_steps(win: ViewerWindow):
    """A step key's picture is drawn a moment after the key (``STEP_WAIT_MS``)."""
    from PySide6 import QtTest

    while win._step_timer.isActive():  # single-shot, so it ends
        QtTest.QTest.qWait(5)


def _press(widget, key):
    from PySide6 import QtTest

    QtTest.QTest.keyClick(widget, key)
    _wait_for_steps(widget.window())
    QtWidgets.QApplication.processEvents()


def test_arrow_keys_go_to_the_focused_slider_not_the_active_dimension(win: ViewerWindow, app: QtWidgets.QApplication):
    """Review finding: window-wide Left/Right shortcuts pre-empted a focused slider."""
    from PySide6 import QtCore

    win.show()
    app.processEvents()
    seg = win.dim_controls["segment"]._slider
    before = (need(win.vm.pane._selection).segment, need(win.vm.pane._selection).axial)
    seg.setFocus()
    _press(seg, QtCore.Qt.Key.Key_Left)
    assert need(win.vm.pane._selection).segment == before[0] - 1 and need(win.vm.pane._selection).axial == before[1]
    # focus on something without its own use for arrows (here: a button), the window steps the active dimension
    button = win.dim_controls["tof"].play_button
    button.setFocus()
    _press(button, QtCore.Qt.Key.Key_Left)  # (Right would clamp: axial 3 is the last in segment -1)
    assert need(win.vm.pane._selection).axial == before[1] - 1 and need(win.vm.pane._selection).segment == before[0] - 1
    _press(button, QtCore.Qt.Key.Key_PageUp)
    assert need(win.vm.pane._selection).segment == before[0]
    from PySide6 import QtTest

    win.pages.setFocus()
    for clicked in (win.mode_control._buttons[0], win.dim_controls["axial"]._prev):
        QtTest.QTest.mouseClick(clicked, QtCore.Qt.MouseButton.LeftButton)  # Space must not re-click a clicked button
        _press(win.focusWidget(), QtCore.Qt.Key.Key_Space)
        assert win.vm.pane.playing
        _press(win.focusWidget(), QtCore.Qt.Key.Key_Space)
        assert not win.vm.pane.playing
    win.rail.open("data")
    win.path_edit.setFocus()  # ...but a text field gets its space
    _press(win.path_edit, QtCore.Qt.Key.Key_Space)
    assert not win.vm.pane.playing and win.path_edit.text().endswith(" ")


@pytest.fixture
def steps(win: ViewerWindow, app: QtWidgets.QApplication, monkeypatch):
    """The pictures drawn, as ``(segment, axial)``, in a shown window where no widget takes the step keys."""
    win.vm.load(small_demo(num_segments=21))
    win.show()
    win.dim_controls["tof"].play_button.setFocus()
    app.processEvents()
    pane = win.vm.pane
    drawn: list[tuple[int, int]] = []
    render = pane._render

    def counted(*args, **kwargs):
        drawn.append((args[1].segment, args[1].axial))
        return render(*args, **kwargs)

    monkeypatch.setattr(pane, "_render", counted)
    # QTest handles events after each key: no picture before a test's last key, also on a slow computer
    monkeypatch.setattr(window, "STEP_WAIT_MS", 200)
    return drawn


def _press_all(win: ViewerWindow, *keys: QtCore.Qt.Key):
    """Key presses that all wait when the event loop comes to them, as after a slow step."""
    from PySide6 import QtTest

    for key in keys:
        QtTest.QTest.keyClick(win, key)
    _wait_for_steps(win)


def test_waiting_steps_of_a_held_key_are_drawn_once(win: ViewerWindow, steps):
    Key = QtCore.Qt.Key
    _press_all(win, *[Key.Key_PageUp] * 6)
    assert [segment for segment, _ in steps] == [6]
    _press_all(win, Key.Key_PageUp)  # and a single press is one step, as before
    assert [segment for segment, _ in steps] == [6, 7]
    _press_all(win, *[Key.Key_PageDown] * 3)
    assert [segment for segment, _ in steps] == [6, 7, 4]
    axial = steps[-1][1]
    _press_all(win, *[Key.Key_Left] * 2)
    assert steps[-1] == (4, axial - 2) and len(steps) == 4


def test_steps_past_the_end_are_not_kept_for_the_way_back(win: ViewerWindow, steps):
    Key = QtCore.Qt.Key
    _press_all(win, *[Key.Key_PageUp] * 30, *[Key.Key_PageDown] * 2)
    assert need(win.vm.pane._selection).segment == 8  # the last is 10


def test_a_command_runs_after_the_steps_pressed_before_it(win: ViewerWindow, steps):
    from PySide6 import QtTest

    Key = QtCore.Qt.Key
    QtTest.QTest.keyClick(win, Key.Key_PageUp)
    win.mode_control._buttons[1].click()
    assert win.vm.pane.slice_mode is ImageType.VIEWGRAM and need(win.vm.pane._selection).segment == 1
    assert not win._step_timer.isActive()
    win._run_waiting_steps()
    assert need(win.vm.pane._selection).segment == 1  # not run a second time


def test_a_click_in_the_pane_acts_on_the_slice_the_keys_before_it_lead_to(win: ViewerWindow, steps):
    """Review finding: the pane's own commands locked the levels, or froze a line, of the slice before the step."""
    from PySide6 import QtTest

    QtTest.QTest.keyClick(win, QtCore.Qt.Key.Key_PageUp)
    locked = win.level_control._buttons[list(LevelMode).index(LevelMode.LOCKED)]
    at_lock = []
    locked.clicked.connect(lambda: at_lock.append(need(win.vm.pane._selection).segment))
    QtTest.QTest.mouseClick(locked, QtCore.Qt.MouseButton.LeftButton)
    assert win.vm.pane.level_mode is LevelMode.LOCKED and at_lock == [1]
    QtTest.QTest.keyClick(win, QtCore.Qt.Key.Key_PageUp)
    viewport = win.pane.glw.viewport()
    QtTest.QTest.mouseClick(viewport, QtCore.Qt.MouseButton.LeftButton, pos=viewport.rect().center())
    assert need(win.vm.pane._selection).segment == 2 and not win._step_timer.isActive()


def test_a_key_of_a_focused_control_acts_after_the_steps_pressed_before_it(win: ViewerWindow, steps):
    from PySide6 import QtTest

    Key = QtCore.Qt.Key
    button = win.level_control._buttons[list(LevelMode).index(LevelMode.ADAPTIVE)]
    button.setFocus()
    at_lock = []
    win.level_control.choiceChanged.connect(lambda _: at_lock.append(need(win.vm.pane._selection).segment))
    QtTest.QTest.keyClick(button, Key.Key_PageUp)
    QtTest.QTest.keyClick(button, Key.Key_Right)  # chooses Locked
    assert win.vm.pane.level_mode is LevelMode.LOCKED and at_lock == [1]


def _row_part(win: ViewerWindow, dim: str, part: str) -> QtWidgets.QSlider | QtWidgets.QSpinBox:
    """The slider or the number box of a row, focused."""
    row = win.dim_controls[dim]
    widget = row._slider if part == "slider" else row._spin
    widget.setFocus()
    return widget


@pytest.mark.parametrize(
    ("part", "key"),
    [
        ("slider", QtCore.Qt.Key.Key_Right),  # goes through the window's shortcut
        ("slider", QtCore.Qt.Key.Key_Up),  # goes straight to the slider
        ("spin", QtCore.Qt.Key.Key_Up),
    ],
)
def test_waiting_repeats_of_a_key_on_a_slider_or_number_box_are_drawn_once(win: ViewerWindow, steps, part, key):
    from PySide6 import QtTest

    widget = _row_part(win, "segment", part)
    for n in range(1, 7):
        QtTest.QTest.keyClick(widget, key)
        assert widget.value() == n and steps == []  # the control itself moves at once
    _wait_for_steps(win)
    assert [segment for segment, _ in steps] == [widget.value()]
    QtTest.QTest.keyClick(widget, QtCore.Qt.Key.Key_Down)  # a single press is one step, as before
    _wait_for_steps(win)
    assert [segment for segment, _ in steps[1:]] == [widget.value()] and len(steps) == 2


def test_the_rows_keep_their_own_waiting_values(win: ViewerWindow, steps):
    """The focus moves on to another row while a value waits: both are drawn, and no press is lost."""
    from PySide6 import QtTest

    Key = QtCore.Qt.Key
    axial = need(win.vm.pane._selection).axial
    QtTest.QTest.keyClick(win, Key.Key_Right)  # a waiting step of the row that gets the focus next
    slider = _row_part(win, "axial", "slider")
    QtTest.QTest.keyClick(slider, Key.Key_Down)
    QtTest.QTest.keyClick(slider, Key.Key_Down)
    segment = _row_part(win, "segment", "slider")
    QtTest.QTest.keyClick(segment, Key.Key_Up)
    _wait_for_steps(win)
    assert steps == [(0, axial + 1), (0, axial - 1), (1, axial - 1)]


def test_a_step_button_acts_after_the_value_that_waits(win: ViewerWindow, steps):
    from PySide6 import QtTest

    QtTest.QTest.keyClick(_row_part(win, "segment", "slider"), QtCore.Qt.Key.Key_Right)
    win.dim_controls["segment"]._next.click()
    assert [segment for segment, _ in steps] == [1, 2] and not win._step_timer.isActive()


def test_playback_does_not_put_a_moved_slider_back(win: ViewerWindow, steps):
    from PySide6 import QtTest

    win.vm.pane.toggle_play_axis("tof")
    win._timer.stop()  # the ticks come from the test
    slider = _row_part(win, "segment", "slider")
    for _ in range(3):
        QtTest.QTest.keyClick(slider, QtCore.Qt.Key.Key_Right)
        win._on_timer()
    assert slider.value() == 3 and need(win.vm.pane._selection).segment == 3


def test_a_step_waiting_when_the_window_closes_is_dropped(win: ViewerWindow, steps):
    from PySide6 import QtTest

    QtTest.QTest.keyClick(win, QtCore.Qt.Key.Key_PageUp)
    win.close()
    assert not win._step_timer.isActive()
    win._run_waiting_steps()
    assert steps == []


def _save_as(monkeypatch, path) -> None:
    """The save dialog answers with ``path``."""
    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))


def _answer(monkeypatch, button: QtWidgets.QMessageBox.StandardButton) -> list[str]:
    """The question whether to replace a file is answered with ``button``. Returns the questions asked."""
    asked: list[str] = []

    def question(_parent, _title, text, *_args):
        asked.append(text)
        return button

    monkeypatch.setattr(QtWidgets.QMessageBox, "question", question)
    return asked


def test_save_image_writes_a_png(win: ViewerWindow, tmp_path, monkeypatch):
    out = tmp_path / "slice.png"
    _save_as(monkeypatch, out)
    win._save_image()
    assert out.exists() and out.stat().st_size > 0
    assert win.vm.error is None and win.statusBar().currentMessage() == f"Saved {out}"


def test_the_save_dialog_starts_where_the_last_image_went(win: ViewerWindow, tmp_path, monkeypatch):
    starts: list[str] = []

    def dialog(_parent, _title, start, _filter):
        starts.append(start)
        return str(tmp_path / "view 3.png"), ""

    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", dialog)
    win._save_image()
    win._save_image()
    assert starts == ["slice.png", str(tmp_path / "slice.png")]


def test_a_tag_in_a_file_name_is_shown_as_it_is_in_the_replace_question(win: ViewerWindow, tmp_path, monkeypatch):
    out = tmp_path / "s<b>.png"
    try:
        out.write_bytes(b"old")
    except OSError:
        pytest.skip("this system does not allow such a file name")
    _save_as(monkeypatch, tmp_path / "s<b>")  # the viewer adds the ending, so the save dialog did not ask
    asked = _answer(monkeypatch, QtWidgets.QMessageBox.StandardButton.No)
    win._save_image()
    document = QtGui.QTextDocument()
    document.setHtml(asked[0])
    assert "s<b>.png" in document.toPlainText().replace("\u200b", "")


def test_a_long_file_name_in_an_error_does_not_widen_the_window(win: ViewerWindow):
    win.resize(900, 640)
    win.show()
    QtWidgets.QApplication.processEvents()
    width = win.width()
    win.vm.report_error("Could not read " + "patient_0123_" * 20 + ".hs")
    QtWidgets.QApplication.processEvents()
    assert win.banner.isVisible() and win.width() == width
    win.vm.clear_error()


@pytest.mark.parametrize(
    ("typed", "written"),
    [("slice", "slice.png"), ("tof_0.5", "tof_0.5.png"), ("SLICE.PNG", "SLICE.PNG"), ("slice.jpg", "slice.jpg")],
)
def test_a_name_without_a_picture_ending_is_saved_as_png(win: ViewerWindow, tmp_path, monkeypatch, typed, written):
    _save_as(monkeypatch, tmp_path / typed)
    win._save_image()
    assert [f.name for f in tmp_path.iterdir()] == [written]
    assert not QtGui.QImage(str(tmp_path / written)).isNull()
    assert win.vm.error is None and win.vm.status == f"Saved {tmp_path / written}"


@pytest.mark.parametrize("replace", [True, False])
def test_adding_the_ending_does_not_replace_a_file_unasked(win: ViewerWindow, tmp_path, monkeypatch, replace):
    old = tmp_path / "slice.png"
    old.write_bytes(b"old")
    buttons = QtWidgets.QMessageBox.StandardButton
    asked = _answer(monkeypatch, buttons.Yes if replace else buttons.No)
    status = win.vm.status
    _save_as(monkeypatch, tmp_path / "slice")  # the dialog looked for "slice", which does not exist
    win._save_image()
    assert len(asked) == 1 and "slice.png" in asked[0]
    assert (old.read_bytes() != b"old") is replace
    assert win.vm.error is None and win.vm.status == (f"Saved {old}" if replace else status)


def test_a_complete_name_is_not_asked_about_again(win: ViewerWindow, tmp_path, monkeypatch):
    old = tmp_path / "slice.png"
    old.write_bytes(b"old")
    asked = _answer(monkeypatch, QtWidgets.QMessageBox.StandardButton.No)
    _save_as(monkeypatch, old)  # the dialog itself asked
    win._save_image()
    assert asked == [] and old.read_bytes() != b"old"


def test_an_image_that_cannot_be_written_is_an_error(win: ViewerWindow, tmp_path, monkeypatch):
    _save_as(monkeypatch, tmp_path / "gone" / "slice.png")
    win._save_image()
    assert "Could not save the image" in (win.vm.error or "") and "slice.png" in (win.vm.error or "")
    assert win.banner.isVisibleTo(win)
    _save_as(monkeypatch, tmp_path / "slice.png")
    win._save_image()
    assert win.vm.error is None  # the failure is over


def test_saving_to_the_same_file_again_is_announced_again(win: ViewerWindow, tmp_path, monkeypatch):
    out = tmp_path / "slice.png"
    _save_as(monkeypatch, out)
    win._save_image()
    win.statusBar().clearMessage()  # as the menu does, when the mouse moves over it
    win._save_image()
    assert win.statusBar().currentMessage() == f"Saved {out}"


def test_the_status_line_survives_the_menus(win: ViewerWindow, app: QtWidgets.QApplication):
    """Qt shows the status tip of the menu entry under the mouse, and ours have none (#314)."""
    win.show()
    app.processEvents()
    status = win.vm.status
    assert status and win.statusBar().currentMessage() == status
    bar = win.menu_bar
    for action in bar.actions():
        QtTest.QTest.mouseMove(bar, bar.actionGeometry(action).center())
        app.processEvents()
        assert win.statusBar().currentMessage() == status
    file_menu = bar.actions()[0]
    QtTest.QTest.mouseClick(bar, QtCore.Qt.MouseButton.LeftButton, pos=bar.actionGeometry(file_menu).center())
    popup = QtWidgets.QApplication.activePopupWidget()
    assert isinstance(popup, QtWidgets.QMenu)
    try:
        for action in popup.actions():
            popup.setActiveAction(action)
            assert win.statusBar().currentMessage() == status
        win.vm.status = "news"  # what happens meanwhile is shown too
    finally:
        popup.close()
    app.processEvents()
    assert win.statusBar().currentMessage() == "news"


def test_a_status_tip_is_shown_until_the_mouse_leaves_its_entry(win: ViewerWindow):
    status = win.vm.status
    for tip, shown in (("Save the slice as a picture", "Save the slice as a picture"), ("", status)):
        QtWidgets.QApplication.sendEvent(win, QtGui.QStatusTipEvent(tip))
        assert win.statusBar().currentMessage() == shown


@pytest.mark.skipif(sys.platform == "win32", reason="needs a limit on the size of a file")
def test_a_save_that_runs_out_of_space_is_an_error_and_keeps_the_old_file(win: ViewerWindow, tmp_path, monkeypatch):
    import resource

    old = tmp_path / "slice.png"
    old.write_bytes(b"old")
    _save_as(monkeypatch, old)
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (100, hard))  # a longer write fails, as on a full disk
    try:
        win._save_image()
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert "Could not save the image to slice.png" in (win.vm.error or "")
    assert old.read_bytes() == b"old" and list(tmp_path.iterdir()) == [old]


@pytest.mark.skipif(sys.platform == "win32", reason="needs a limit on the size of a file")
def test_a_file_that_is_written_in_part_only_does_not_replace_the_old_one(tmp_path):
    import resource

    old = tmp_path / "slice.png"
    old.write_bytes(b"old")
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (20_000, hard))
    try:  # so much is written without a buffer: the first call writes 20,000 bytes and reports no error
        with pytest.raises(OSError, match=r"\w"):
            write_file(str(old), b"x" * 100_000)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert old.read_bytes() == b"old" and list(tmp_path.iterdir()) == [old]
    write_file(str(old), b"x" * 100_000)
    assert old.read_bytes() == b"x" * 100_000


def test_a_cancelled_save_changes_nothing(win: ViewerWindow, monkeypatch):
    status = win.vm.status
    _save_as(monkeypatch, "")
    win._save_image()
    assert win.vm.status == status and win.vm.error is None


def test_save_image_during_playback_saves_the_slice_that_was_on_screen(win: ViewerWindow, tmp_path, monkeypatch):
    pane = win.vm.pane
    pane.set_value("tof", 0)
    _save_as(monkeypatch, tmp_path / "settle.png")  # the first export settles the plot's layout
    win._save_image()
    QtWidgets.QApplication.processEvents()
    _save_as(monkeypatch, tmp_path / "expected.png")
    win._save_image()
    pane.toggle_play_axis("tof")

    def slow_answer(*_args, **_kwargs):
        for _ in range(2):
            win._on_timer()  # playback goes on behind the dialog
        return str(tmp_path / "saved.png"), ""

    monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", slow_answer)
    win._save_image()
    assert need(pane._selection).tof != 0 and pane.playing
    saved, expected = (QtGui.QImage(str(tmp_path / name)) for name in ("saved.png", "expected.png"))
    assert not saved.isNull() and saved == expected


def _view_range(win: ViewerWindow):
    (x0, x1), (y0, y1) = win.pane.plot.getViewBox().viewRange()
    return x0, x1, y0, y1


def _image_extent(win: ViewerWindow):
    im = win.vm.pane.image
    return need(im).x0, need(im).x0 + need(im).width, need(im).y0, need(im).y0 + need(im).height


def test_image_is_fixed_no_zoom_pan_or_menu_but_keeps_axes(win: ViewerWindow, app: QtWidgets.QApplication):
    win.resize(1200, 800)
    win.show()
    app.processEvents()
    vb = win.pane.plot.getViewBox()
    assert vb.state["mouseEnabled"] == [False, False]
    assert not win.pane.plot.menuEnabled() and not vb.menuEnabled()
    assert not win.pane.plot.autoBtn.isVisible()
    assert win.pane.plot.getAxis("left").isVisible() and win.pane.plot.getAxis("bottom").isVisible()
    assert _view_range(win) == pytest.approx(_image_extent(win))

    # a wheel event over the image must not change the range
    from PySide6 import QtCore, QtGui

    before = _view_range(win)
    view = win.pane.glw
    centre = view.mapFromScene(vb.mapViewToScene(vb.viewRect().center()))
    ev = QtGui.QWheelEvent(
        QtCore.QPointF(centre),
        QtCore.QPointF(view.mapToGlobal(centre)),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, 240),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(view.viewport(), ev)
    app.processEvents()
    assert _view_range(win) == pytest.approx(before)


def test_view_refits_to_the_image_when_the_slice_geometry_changes(win: ViewerWindow, app: QtWidgets.QApplication):
    for mode in ImageType:
        win.vm.pane.set_slice_mode(mode)
        app.processEvents()
        assert _view_range(win) == pytest.approx(_image_extent(win)), mode


def _settle(app: QtWidgets.QApplication):
    for _ in range(5):
        app.processEvents()


def test_level_boxes_are_not_fixed_width(win: ViewerWindow):
    for edit in win.level_edits.values():
        assert edit.minimumWidth() < edit.maximumWidth()


def test_narrow_window_does_not_cut_off_the_plot_or_the_header(win: ViewerWindow, app: QtWidgets.QApplication):
    win.show()
    win.resize(760, 600)
    _settle(app)
    pane = win.pane
    scene_min = pane.glw.ci.effectiveSizeHint(QtCore.Qt.SizeHint.MinimumSize).width()
    assert pane.glw.width() >= scene_min  # histogram fully visible
    assert pane.chips.width() >= pane.chips.sizeHint().width()  # chips are not squeezed
    assert pane.title_label.text() == win.vm.pane.title  # elided on screen, full text kept


def test_plot_minimum_follows_the_scene_when_its_layout_changes_later(win: ViewerWindow, app: QtWidgets.QApplication):
    """Tick-label widths (and fonts) change after a render, e.g. on a resize or a range change: the view's
    minimum must follow, or a narrow window cuts off the histogram."""
    win.show()
    win.resize(760, 600)
    _settle(app)
    pane = win.pane
    before = pane.glw.minimumWidth()
    pane.plot.getAxis("left").setWidth(300)  # what a wider tick label does, without a re-render
    _settle(app)
    scene_min = pane.glw.ci.effectiveSizeHint(QtCore.Qt.SizeHint.MinimumSize).width()
    assert scene_min > before
    assert pane.glw.minimumWidth() >= scene_min
    assert pane.glw.width() >= scene_min  # histogram fully visible
    pane.plot.getAxis("left").setWidth(None)  # back to automatic: the minimum shrinks again
    _settle(app)
    assert pane.glw.minimumWidth() < scene_min


# ---- TOF profile plot: x fixed to the TOF bins, mouse acts on y only ---------------------------
def _tof_x_range(win: ViewerWindow):
    return tuple(win.pane.tof_view.viewRange()[0])


def _tof_y_range(win: ViewerWindow):
    win.pane.tof_view.updateAutoRange()
    return tuple(win.pane.tof_view.viewRange()[1])


def _wheel_over_tof_plot(win: ViewerWindow, app: QtWidgets.QApplication, delta=240):
    from PySide6 import QtCore, QtGui

    vb, view = win.pane.tof_view, win.pane.tof_plot
    centre = view.mapFromScene(vb.mapViewToScene(vb.viewRect().center()))
    ev = QtGui.QWheelEvent(
        QtCore.QPointF(centre),
        QtCore.QPointF(view.mapToGlobal(centre)),
        QtCore.QPoint(0, 0),
        QtCore.QPoint(0, delta),
        QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.ControlModifier,  # without it the wheel scrolls the column
        QtCore.Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QtWidgets.QApplication.sendEvent(view.viewport(), ev)
    app.processEvents()


class _DoubleClick:
    def __init__(self):
        self.accepted = False

    def double(self):
        return True

    def button(self):
        from PySide6 import QtCore

        return QtCore.Qt.MouseButton.LeftButton

    def accept(self):
        self.accepted = True


@pytest.fixture
def shown(win: ViewerWindow, app: QtWidgets.QApplication):
    win.resize(1200, 800)
    win.show()
    app.processEvents()
    return win


def test_tof_plot_mouse_moves_only_y_and_has_no_menu(shown: ViewerWindow):
    vb = shown.pane.tof_view
    assert vb.state["mouseEnabled"] == [False, True]
    assert vb.autoRangeEnabled()[0] is False and vb.autoRangeEnabled()[1]
    assert not shown.pane.tof_plot.getPlotItem().menuEnabled() and not vb.menuEnabled()


def test_tof_plot_x_range_matches_the_tof_bins_of_each_dataset(shown: ViewerWindow, app: QtWidgets.QApplication):
    from fakes import shifted_tof_source
    from pet_projection_data_visualization.view.tof_plot import tof_x_limits

    assert _tof_x_range(shown) == pytest.approx(tof_x_limits(0, 4))
    shown.vm.load(shifted_tof_source(-3, tof_bins=7))
    app.processEvents()
    assert _tof_x_range(shown) == pytest.approx(tof_x_limits(-3, 3))
    assert tof_x_limits(-3, 3)[0] < -3 and tof_x_limits(-3, 3)[1] > 3
    shown.vm.pane.hover_at(0, 3)
    app.processEvents()
    assert shown.vm.pane.tof_profile is not None
    assert _tof_x_range(shown) == pytest.approx(tof_x_limits(-3, 3))  # a new LOR keeps the x-range
    shown.vm.pane.hover_at(5, 2)
    app.processEvents()
    assert _tof_x_range(shown) == pytest.approx(tof_x_limits(-3, 3))


def test_tof_plot_wheel_zooms_y_only_and_double_click_or_auto_button_refits(
    shown: ViewerWindow, app: QtWidgets.QApplication
):
    shown.vm.pane.hover_at(0, 3)
    app.processEvents()
    x0, fitted = _tof_x_range(shown), _tof_y_range(shown)
    assert fitted[0] >= 0  # counts are >= 0: y never shows below 0

    _wheel_over_tof_plot(shown, app)
    assert _tof_x_range(shown) == pytest.approx(x0)
    zoomed = tuple(shown.pane.tof_view.viewRange()[1])
    assert zoomed[1] - zoomed[0] < fitted[1] - fitted[0]
    assert not shown.pane.tof_view.autoRangeEnabled()[1]  # the user zoomed: a new profile keeps the zoom
    shown.vm.pane.hover_at(1, 3)
    app.processEvents()
    assert tuple(shown.pane.tof_view.viewRange()[1]) == pytest.approx(zoomed)

    ev = _DoubleClick()
    shown.pane.tof_view.mouseClickEvent(ev)  # pyrefly: ignore[bad-argument-type]  # a stand-in for pyqtgraph's event
    assert ev.accepted and shown.pane.tof_view.autoRangeEnabled()[1]
    assert shown.pane.tof_view.autoRangeEnabled()[0] is False
    refitted, counts = _tof_y_range(shown), need(shown.vm.pane.tof_profile).y
    assert refitted != pytest.approx(zoomed)
    assert refitted[0] <= min(counts) and max(counts) <= refitted[1]  # the whole profile is in view
    assert _tof_x_range(shown) == pytest.approx(x0)

    _wheel_over_tof_plot(shown, app)
    shown.pane.tof_plot.getPlotItem().autoBtnClicked()  # pyqtgraph's "A" button
    assert shown.pane.tof_view.autoRangeEnabled()[0] is False and shown.pane.tof_view.autoRangeEnabled()[1]
    assert _tof_y_range(shown) == pytest.approx(refitted)
    assert _tof_x_range(shown) == pytest.approx(x0)


def test_tof_plot_fits_the_counts_of_another_data_set_again(shown: ViewerWindow, app: QtWidgets.QApplication):
    from fakes import shifted_tof_source

    shown.vm.pane.hover_at(0, 3)
    app.processEvents()
    _wheel_over_tof_plot(shown, app)
    assert not shown.pane.tof_view.autoRangeEnabled()[1]
    shown.vm.load(shifted_tof_source(-3, tof_bins=7))
    app.processEvents()
    shown.vm.pane.hover_at(0, 3)
    app.processEvents()
    fitted, counts = _tof_y_range(shown), need(shown.vm.pane.tof_profile).y
    assert fitted[0] <= min(counts) and max(counts) <= fitted[1]
    assert shown.pane.tof_view.autoRangeEnabled()[0] is False  # the TOF bins stay fixed


def test_tof_plot_y_cannot_be_panned_below_zero_for_non_negative_counts(
    shown: ViewerWindow, app: QtWidgets.QApplication
):
    shown.vm.pane.hover_at(0, 3)
    app.processEvents()
    vb = shown.pane.tof_view
    assert vb.state["limits"]["yLimits"][0] == 0.0
    vb.translateBy(y=-1e6)
    app.processEvents()
    assert vb.viewRange()[1][0] >= 0.0
    vb.set_floor(None)
    assert vb.state["limits"]["yLimits"][0] is None


# ---- orientation (docs/ORIENTATION.md; the model side is pinned in tests/model/test_orientation.py) ----------
def _asymmetric_source():
    """views 2..5, axial 5..7, tangential -2..2; each bin holds 100 * view + 10 * axial + tangential."""
    import dataclasses

    from pet_projection_data_visualization.sources import ArraySource

    arr = np.array(
        [[[100 * v + 10 * a + t for t in range(-2, 3)] for a in range(5, 8)] for v in range(2, 6)], dtype=np.float32
    )
    src = ArraySource({0: arr}, name="asymmetric")
    src.info = dataclasses.replace(src.info, min_view=2, max_view=5, axial_ranges={0: (5, 7)})
    return src


@pytest.mark.parametrize(
    ("mode", "rows", "cols"),
    [
        (ImageType.SINOGRAM, ("view", 2, 5), ("tangential", -2, 2)),
        (ImageType.VIEWGRAM, ("axial", 5, 7), ("tangential", -2, 2)),
        (ImageType.TANGENTIAL, ("view", 2, 5), ("axial", 5, 7)),
    ],
)
def test_row_0_is_drawn_at_the_top_and_column_0_at_the_left(
    shown: ViewerWindow, app: QtWidgets.QApplication, mode, rows, cols
):
    win = shown
    win.vm.load(_asymmetric_source())
    win.vm.pane.set_slice_mode(mode)
    _settle(app)
    vb = win.pane.plot.getViewBox()
    assert vb.yInverted() and not vb.xInverted()
    assert win.pane.plot.getAxis("left").labelText == rows[0] and win.pane.plot.getAxis("bottom").labelText == cols[0]
    n_rows, n_cols = rows[2] - rows[1] + 1, cols[2] - cols[1] + 1
    assert need(win.pane.img.image).shape == (n_rows, n_cols)
    rect = win.pane.img.mapRectToView(win.pane.img.boundingRect())
    assert (need(rect).left(), need(rect).top(), need(rect).width(), need(rect).height()) == pytest.approx(
        (cols[1] - 0.5, rows[1] - 0.5, n_cols, n_rows)  # integer axis values are pixel centres
    )

    def scene_of(r, c):  # where the centre of image pixel (row r, column c) lands in the scene
        p = win.pane.img.mapToScene(QtCore.QPointF(c + 0.5, r + 0.5))
        return p.x(), p.y()

    def axes_of(r, c):  # the axis values at that pixel centre
        p = vb.mapSceneToView(win.pane.img.mapToScene(QtCore.QPointF(c + 0.5, r + 0.5)))
        return p.x(), p.y()

    top_left, bottom_left, top_right = scene_of(0, 0), scene_of(n_rows - 1, 0), scene_of(0, n_cols - 1)
    assert bottom_left[1] > top_left[1] and bottom_left[0] == pytest.approx(top_left[0])  # last row is lower
    assert top_right[0] > top_left[0] and top_right[1] == pytest.approx(top_left[1])  # last column is right
    assert axes_of(0, 0) == pytest.approx((cols[1], rows[1]))
    assert axes_of(n_rows - 1, n_cols - 1) == pytest.approx((cols[2], rows[2]))


def test_arrow_keys_choose_a_segment_of_the_focused_switch(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtCore

    Key = QtCore.Qt.Key
    win.show()
    app.processEvents()
    pane = win.vm.pane
    before = pane._selection
    control = win.pane.line_mode_control
    control._buttons[0].setFocus()
    _press(control._buttons[0], Key.Key_Right)
    assert pane.line_mode is LineMode.COLUMN and pane._selection == before
    _press(win.focusWidget(), Key.Key_Right)
    assert pane.line_mode is LineMode.FREE
    _press(win.focusWidget(), Key.Key_Left)
    assert pane.line_mode is LineMode.COLUMN and pane._selection == before
    win.pages.setFocus()
    _press(win.pages, Key.Key_Right)  # no switch has the focus: the slice steps
    assert pane._selection != before and pane.line_mode is LineMode.COLUMN
