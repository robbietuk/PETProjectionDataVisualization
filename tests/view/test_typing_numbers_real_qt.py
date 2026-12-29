# SPDX-License-Identifier: Apache-2.0
"""Typing into the number boxes, key by key, also while the slices play (PySide6, offscreen)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtTest import QTest

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.view.window import KEY_STATE, ViewerWindow
from pet_projection_data_visualization.viewmodel import ImageType, LevelMode, ViewerViewModel

Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def settings(tmp_path: Path):
    return QtCore.QSettings(str(tmp_path / "settings.ini"), QtCore.QSettings.Format.IniFormat)


@pytest.fixture
def win(app: QtWidgets.QApplication, settings: QtCore.QSettings):
    w = ViewerWindow(ViewerViewModel(as_is), settings=settings)
    w.resize(1320, 840)
    w.show()
    assert w.vm.load(small_demo())
    app.processEvents()
    yield w
    w._timer.stop()
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _start_typing(box: QtWidgets.QWidget, text: str) -> None:
    """Select what is in the box and type over it, without Enter."""
    box.setFocus()
    assert box.hasFocus()
    QTest.keyClick(box, Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier)
    QTest.keyClicks(box, text)


def _enter(win: ViewerWindow, box: QtWidgets.QWidget) -> None:
    QTest.keyClick(box, Key.Key_Return)
    win._run_waiting_steps()


def _play(win: ViewerWindow, dim: str) -> None:
    win.vm.pane.toggle_play_axis(dim)
    win._timer.stop()  # the test makes the steps


def _selected(win: ViewerWindow, dim: str) -> int:
    return need(win.vm.pane._selection).get(dim)


@pytest.fixture
def asked(win: ViewerWindow, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """The values that the rows ask the view model for."""
    values: list[tuple[str, int]] = []
    set_value = win.vm.pane.set_value

    def note(dim: str, value: int) -> None:
        values.append((dim, value))
        set_value(dim, value)

    monkeypatch.setattr(win.vm.pane, "set_value", note)
    return values


def test_playback_leaves_a_level_alone_while_it_is_typed(win: ViewerWindow):
    pane, high, low = win.vm.pane, win.level_edits["high"], win.level_edits["low"]
    _play(win, "tof")
    _start_typing(high, "25")
    before = pane.levels
    pane.tick()
    assert pane.levels != before and high.text() == "25"
    assert float(low.text()) == pytest.approx(need(pane.levels)[0], rel=1e-5)  # the other box follows
    QTest.keyClicks(high, "0")
    _enter(win, high)
    assert pane.level_mode is LevelMode.LOCKED and need(pane.levels)[1] == 250 and high.text() == "250"


def test_a_step_between_selecting_and_typing_a_level(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    _play(win, "tof")
    _start_typing(high, "")
    before = high.text()
    pane.tick()
    assert high.text() != before  # nothing typed yet: the box follows
    QTest.keyClicks(high, "250")
    _enter(win, high)
    assert need(pane.levels)[1] == 250


@pytest.mark.parametrize("clicks", [1, 2])  # the second selects a part of the number
def test_typing_replaces_a_level_that_changed_after_a_click_into_the_box(win: ViewerWindow, clicks):
    pane, high = win.vm.pane, win.level_edits["high"]
    _play(win, "tof")
    click = QTest.mouseClick if clicks == 1 else QTest.mouseDClick
    click(high, QtCore.Qt.MouseButton.LeftButton, pos=QtCore.QPoint(16, high.height() // 2))
    assert high.selectedText() != high.text()
    pane.tick()
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)  # nothing typed: the box follows
    QTest.keyClicks(high, "2")
    assert high.text() == "2"


def test_typing_replaces_an_axis_number_that_changed_after_a_click_into_the_box(win: ViewerWindow):
    pane, box = win.vm.pane, win.dim_controls["axial"]._spin
    pane.set_value("axial", 1)
    box.setFocus()
    box.lineEdit().deselect()
    pane.set_value("segment", 1)  # its own number stays: the cursor does too
    assert not box.lineEdit().hasSelectedText()
    _play(win, "axial")
    pane.tick()
    assert box.text() == "2"
    QTest.keyClicks(box, "1")
    assert box.text() == "1"


@pytest.mark.parametrize("moved_by", ["click", "Tab"])
def test_a_level_box_entered_from_a_half_typed_axis_box_shows_the_new_slice(win: ViewerWindow, moved_by):
    """The slice is read while the focus moves."""
    pane, high = win.vm.pane, win.level_edits["high"]
    before = high.text()
    _start_typing(win.dim_controls["axial"]._spin, "1")
    if moved_by == "click":
        QTest.mouseClick(high, QtCore.Qt.MouseButton.LeftButton)
    else:
        high.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    assert _selected(win, "axial") == 1
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5) != float(before)


@pytest.mark.parametrize("typed", ["", "250"])
def test_a_level_box_follows_after_the_window_was_left(win: ViewerWindow, app: QtWidgets.QApplication, typed):
    pane, high = win.vm.pane, win.level_edits["high"]
    _start_typing(high, typed)
    other = QtWidgets.QWidget()
    other.show()
    other.activateWindow()
    app.processEvents()
    assert not high.hasFocus()
    other.close()
    win.activateWindow()
    app.processEvents()
    assert high.hasFocus()
    pane.set_level_mode(LevelMode.ADAPTIVE)
    _play(win, "tof")
    pane.tick()
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)


def test_a_level_box_follows_again_after_enter(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    _start_typing(high, "250")
    _enter(win, high)
    pane.set_level_mode(LevelMode.ADAPTIVE)
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)
    _start_typing(high, "50")
    _enter(win, high)
    assert need(pane.levels)[1] == 50


@pytest.mark.parametrize("first", ["", "1"])  # before anything is typed, or to correct what was
def test_a_step_between_selecting_and_typing_an_axis_number(win: ViewerWindow, first):
    pane, box = win.vm.pane, win.dim_controls["axial"]._spin
    _play(win, "axial")
    _start_typing(box, first)
    QTest.keyClick(box, Key.Key_A, QtCore.Qt.KeyboardModifier.ControlModifier)
    pane.tick()
    QTest.keyClicks(box, "5")
    _enter(win, box)
    assert _selected(win, "axial") == 5


def test_typing_the_level_shown_locks_it_when_the_levels_move_on_meanwhile(win: ViewerWindow):
    """Common with counts: the maximum goes from 3 to 4 while the user types 3."""
    pane, high = win.vm.pane, win.level_edits["high"]
    _play(win, "tof")
    number = high.text()
    _start_typing(high, number)
    pane.tick()
    assert high.text() == number
    _enter(win, high)
    assert pane.level_mode is LevelMode.LOCKED and need(pane.levels)[1] == float(number)


def test_retyping_the_level_of_now_changes_nothing(win: ViewerWindow):
    high = win.level_edits["high"]
    _start_typing(high, high.text())
    _enter(win, high)
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE
    _play(win, "tof")
    win.vm.pane.tick()  # typing is done: the box follows
    assert float(high.text()) == pytest.approx(need(win.vm.pane.levels)[1], rel=1e-5)


def test_the_context_menu_leaves_the_cursor_where_it_was(win: ViewerWindow):
    high = win.level_edits["high"]
    _start_typing(high, "25")
    QTest.keyClick(high, Key.Key_Left)
    menu = high.createStandardContextMenu()
    menu.popup(high.mapToGlobal(high.rect().center()))
    assert menu.isVisible()
    menu.close()
    menu.deleteLater()
    QTest.keyClicks(high, "5")
    assert high.text() == "255"


def test_a_level_box_left_without_a_number_shows_the_level_of_now(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    _play(win, "tof")
    _start_typing(high, "-")
    pane.tick()
    win.pages.setFocus()
    assert pane.level_mode is LevelMode.ADAPTIVE
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)
    pane.tick()
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)


def test_a_refused_level_is_replaced_by_the_level_of_now(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    _play(win, "tof")
    _start_typing(high, "-5")
    pane.tick()
    _enter(win, high)
    assert pane.level_mode is LevelMode.ADAPTIVE
    assert float(high.text()) == pytest.approx(need(pane.levels)[1], rel=1e-5)


@pytest.mark.parametrize("playing", ["tof", "segment"])
def test_playback_leaves_an_axis_box_alone_while_it_is_typed(win: ViewerWindow, playing):
    """Another axis plays, or the one typed into."""
    pane, box = win.vm.pane, win.dim_controls["segment"]._spin
    pane.set_value("segment", 0)
    _play(win, playing)
    _start_typing(box, "-")
    for _ in range(2):
        pane.tick()
        assert box.text() == "-"
    assert box.value() == win.dim_controls["segment"]._slider.value() == _selected(win, "segment")
    QTest.keyClicks(box, "1")
    _enter(win, box)
    assert _selected(win, "segment") == -1 and box.text() == "-1"
    if playing == "segment":  # typing is done: the box follows again
        pane.tick()
        assert box.text() == str(_selected(win, "segment")) != "-1"


def test_a_step_from_9_to_10_keeps_the_whole_number_selected(win: ViewerWindow):
    pane, box = win.vm.pane, win.dim_controls["view"]._spin
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_value("view", 9)
    _play(win, "view")
    _start_typing(box, "")
    pane.tick()
    assert box.text() == "10"
    QTest.keyClicks(box, "5")
    _enter(win, box)
    assert _selected(win, "view") == 5


@pytest.mark.parametrize("done", ["arrow at the end", "left and entered again"])
def test_an_axis_box_follows_playback_again_once_typing_is_done(win: ViewerWindow, done):
    """In both cases Qt itself still calls the text modified."""
    pane, box = win.vm.pane, win.dim_controls["axial"]._spin
    pane.set_value("axial", 1)
    _play(win, "axial")
    if done == "arrow at the end":
        _start_typing(box, str(box.maximum()))
        QTest.keyClick(box, Key.Key_Up)
    else:
        _start_typing(box, "2")
        win.pages.setFocus()
        box.setFocus()
    win._run_waiting_steps()
    typed = box.text()
    pane.tick()
    assert box.text() == str(_selected(win, "axial")) != typed


def test_the_wheel_over_the_slider_goes_on_from_a_typed_number(win: ViewerWindow):
    pane, row = win.vm.pane, win.dim_controls["axial"]
    pane.set_value("axial", 1)
    _start_typing(row._spin, "5")
    slider = row._slider
    centre = QtCore.QPointF(slider.rect().center())
    none = QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier
    wheel = QtGui.QWheelEvent(
        centre, slider.mapToGlobal(centre), QtCore.QPoint(), QtCore.QPoint(0, -120), *none,
        QtCore.Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    QtWidgets.QApplication.sendEvent(slider, wheel)
    win._run_waiting_steps()
    assert 1 < _selected(win, "axial") < 5 and row._spin.value() == _selected(win, "axial")


def test_a_typed_axial_position_survives_a_new_range(win: ViewerWindow):
    """The segments have different numbers of axial positions."""
    pane, box = win.vm.pane, win.dim_controls["axial"]._spin
    pane.set_value("axial", box.maximum())
    _start_typing(box, "1")
    last = box.maximum()
    pane.set_value("segment", win.dim_controls["segment"]._spin.maximum())
    assert box.maximum() < last and box.text() == "1"
    _enter(win, box)
    assert _selected(win, "axial") == 1


def test_a_typed_number_is_loaded_once(win: ViewerWindow, asked: list[tuple[str, int]]):
    win.vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    dim = "view"
    box = win.dim_controls[dim]._spin
    number = box.maximum()
    assert number >= 10  # two digits
    _start_typing(box, str(number)[0])
    win._run_waiting_steps()
    QTest.keyClicks(box, str(number)[1:])
    win._run_waiting_steps()
    assert asked == []
    _enter(win, box)
    win.pages.setFocus()
    win._run_waiting_steps()
    assert asked == [(dim, number)]
    box.setFocus()
    QTest.keyClick(box, Key.Key_Down)  # an arrow key needs no Enter
    win._run_waiting_steps()
    assert asked == [(dim, number), (dim, number - 1)]


def test_leaving_an_axis_box_takes_the_number(win: ViewerWindow):
    box = win.dim_controls["axial"]._spin
    _start_typing(box, "2")
    win.pages.setFocus()
    win._run_waiting_steps()
    assert _selected(win, "axial") == 2


def test_a_play_button_starts_from_the_typed_number(win: ViewerWindow):
    row = win.dim_controls["axial"]
    _start_typing(row._spin, "2")
    QTest.mouseClick(row.play_button, QtCore.Qt.MouseButton.LeftButton)
    win._timer.stop()
    assert win.vm.pane.play_axis == "axial" and _selected(win, "axial") == 2


def test_closing_saves_a_typed_speed(win: ViewerWindow, settings: QtCore.QSettings):
    win.rail.open("settings")
    _start_typing(win.fps_spin, "12")
    win.close()
    assert '"fps": 12' in str(settings.value(KEY_STATE))


def test_closing_does_not_read_the_typed_slice(win: ViewerWindow, asked: list[tuple[str, int]]):
    row = win.dim_controls["axial"]
    _start_typing(row._spin, "2")
    win.close()
    assert not win._step_timer.isActive() and asked == []
    assert row._spin.value() == row._slider.value() == _selected(win, "axial") != 2


@pytest.mark.parametrize("typing", [False, True])
def test_space_plays_in_a_window_that_is_shown_again(win: ViewerWindow, app: QtWidgets.QApplication, typing):
    if typing:
        _start_typing(win.dim_controls["axial"]._spin, "2")
    win.close()
    win.show()
    win.activateWindow()
    app.processEvents()
    QTest.keyClick(need(win.focusWidget()), Key.Key_Space)
    assert win.vm.pane.playing


def test_a_level_that_is_not_a_number_is_put_back_with_a_message(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    shown = high.text()
    _start_typing(high, "12abc")
    _enter(win, high)
    assert high.text() == shown and pane.level_mode is LevelMode.ADAPTIVE
    assert win.statusBar().currentMessage().startswith('Ignored Max level "12abc": type a number')
    pane.release_freeze()  # another message
    status = win.statusBar().currentMessage()
    win.pages.setFocus()  # leaving the box again says nothing
    assert win.statusBar().currentMessage() == status


@pytest.mark.parametrize("typed", ["1", "99", "-", ""])
def test_esc_gives_up_a_typed_axis_number_and_nothing_else(win: ViewerWindow, asked: list[tuple[str, int]], typed):
    pane, box = win.vm.pane, win.dim_controls["segment"]._spin
    pane.set_value("segment", 0)
    asked.clear()
    pane.toggle_freeze()
    _start_typing(box, typed)
    if not typed:
        QTest.keyClick(box, Key.Key_Delete)
    assert box.text() == typed
    QTest.keyClick(box, Key.Key_Escape)
    assert box.text() == "0" and box.lineEdit().selectedText() == "0" and pane.frozen_at is not None
    win.pages.setFocus()
    win._run_waiting_steps()
    assert asked == [] and _selected(win, "segment") == 0
    QTest.keyClick(win.pages, Key.Key_Escape)  # nothing is being typed
    assert pane.frozen_at is None


def test_esc_gives_up_a_typed_level_and_nothing_else(win: ViewerWindow):
    pane, high = win.vm.pane, win.level_edits["high"]
    pane.toggle_freeze()
    shown = high.text()
    _start_typing(high, "6e6")
    QTest.keyClick(high, Key.Key_Escape)
    assert high.text() == high.selectedText() == shown and pane.frozen_at is not None
    win.pages.setFocus()
    assert high.text() == shown and pane.level_mode is LevelMode.ADAPTIVE
    high.setFocus()
    QTest.keyClick(high, Key.Key_Escape)  # in the box, but nothing is being typed
    assert pane.frozen_at is None


def test_esc_shows_the_slice_of_now_in_a_box_whose_axis_played_on(win: ViewerWindow):
    pane, box = win.vm.pane, win.dim_controls["axial"]._spin
    _play(win, "axial")
    _start_typing(box, "7")
    pane.tick()
    QTest.keyClick(box, Key.Key_Escape)
    assert box.text() == str(_selected(win, "axial"))
    pane.tick()
    assert box.text() == str(_selected(win, "axial"))  # the box follows again


def test_esc_gives_up_a_typed_speed_before_it_closes_the_flyout(win: ViewerWindow):
    win.rail.open("settings")
    fps = win.vm.pane.fps
    _start_typing(win.fps_spin, "12")
    QTest.keyClick(win.fps_spin, Key.Key_Escape)
    assert win.rail.open_flyout == "settings" and win.fps_spin.text() == f"{fps} fps"
    QTest.keyClick(win.fps_spin, Key.Key_Escape)
    assert win.rail.open_flyout is None and win.vm.pane.fps == fps


@pytest.mark.parametrize("box", ["level", "axial", "tof"])
def test_enter_gives_the_keys_back_to_the_slice(win: ViewerWindow, app: QtWidgets.QApplication, box: str):
    """Right did nothing after a number was typed: it moved the cursor in the box (#513)."""
    line = win.level_edits["high"] if box == "level" else win.dim_controls[box]._spin
    _start_typing(line, "3")
    _enter(win, line)
    app.processEvents()
    assert not line.hasFocus()
    if box == "axial":
        assert _selected(win, "axial") == 3
    before = _selected(win, "axial")
    QTest.keyClick(need(win.focusWidget()), Key.Key_Right)
    win._run_waiting_steps()
    assert _selected(win, "axial") == before + 1


@pytest.mark.parametrize(("typed", "shown"), [("99", 7), ("-5", 0), ("12345678901234567890", 7), ("-", 4), ("", 4)])
def test_a_slice_number_out_of_range_goes_to_the_nearest_one(win: ViewerWindow, typed: str, shown: int):
    box = win.dim_controls["axial"]._spin
    assert (box.minimum(), box.maximum()) == (0, 7)
    win.vm.pane.set_value("axial", 4)
    _start_typing(box, typed)
    if typed:
        assert box.text() == typed  # every key counts: "99" used to end as 9, or as nothing
    _enter(win, box)
    assert _selected(win, "axial") == shown and box.value() == shown and box.text() == str(shown)


def test_a_slice_box_takes_only_whole_numbers(win: ViewerWindow):
    box = win.dim_controls["axial"]._spin
    _start_typing(box, "a1.x2")
    assert box.text() == "12"


def test_a_number_with_a_unit_goes_to_the_nearest_one_too(win: ViewerWindow):
    box = win.fps_spin
    for typed, value in (("9999", box.maximum()), ("6", 6)):
        win.rail.open("settings")
        _start_typing(box, typed)
        QTest.keyClick(box, Key.Key_Return)
        assert box.value() == value and win.vm.pane.fps == value


@pytest.mark.parametrize("entered", ["level", "axis"])
def test_enter_leaves_the_focus_where_the_user_took_it_meanwhile(win: ViewerWindow, entered):
    """The focus moves a moment after Enter. While a slow slice is read, the user can have clicked another box."""
    low = win.level_edits["low"]
    box = win.level_edits["high"] if entered == "level" else win.dim_controls["axial"]._spin
    _start_typing(box, "3")
    QTest.keyClick(box, Key.Key_Return)
    low.setFocus()
    QTest.keyClicks(low, "1")
    win._app().processEvents()
    assert low.hasFocus() and low.text().endswith("1")


def test_a_pasted_number_of_any_length_goes_to_the_last_slice(win: ViewerWindow):
    box = win.dim_controls["axial"]._spin
    assert box.valueFromText("9" * 5000) == box.maximum()  # int() refuses more than 4300 digits
    assert box.valueFromText("-" + "9" * 5000) == box.minimum()
