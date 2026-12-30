# SPDX-License-Identifier: Apache-2.0
"""The icon rail of #36 (phase 2): hover peeks, click pins, Esc and clicks elsewhere close, keyboard
access, and the four flyouts' content. Real PySide6 + pyqtgraph, offscreen."""

import dataclasses
import os
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.view.label_text import breakable
from pet_projection_data_visualization.view.rail import IconRail
from pet_projection_data_visualization.view.theme import DARK, LIGHT
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel

Key = QtCore.Qt.Key


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def _factory(obj):
    return small_demo() if isinstance(obj, str) else obj


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(_factory, demo_factory=small_demo, stir_probe=lambda: (False, "STIR not found. Install it"))
    w = ViewerWindow(vm)
    vm.load_demo()
    w.resize(1320, 840)
    w.show()
    app.processEvents()
    yield w
    w.rail.open(None)
    w._timer.stop()
    w.close()
    if w.palette_tokens is not DARK:
        w.set_palette(DARK)  # the theme is application-wide: leave it as it was
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _hover(widget, inside=True):
    kind = QtCore.QEvent.Type.Enter if inside else QtCore.QEvent.Type.Leave
    QtWidgets.QApplication.sendEvent(widget, QtCore.QEvent(kind))
    QtWidgets.QApplication.processEvents()


def _press(widget, key):
    QtTest.QTest.keyClick(widget, key)
    QtWidgets.QApplication.processEvents()


def _click(widget, pos=None):
    QtTest.QTest.mouseClick(
        widget,
        QtCore.Qt.MouseButton.LeftButton,
        QtCore.Qt.KeyboardModifier.NoModifier,
        pos if pos is not None else widget.rect().center(),
    )
    QtWidgets.QApplication.processEvents()


def _click_checkbox(checkbox):
    """Click inside the check box's click area. The flyout stretches the widget, and a check box only
    toggles when the press lands on its indicator or label, which may end before the widget's centre."""
    opt = QtWidgets.QStyleOptionButton()
    checkbox.initStyleOption(opt)
    hit = checkbox.style().subElementRect(QtWidgets.QStyle.SubElement.SE_CheckBoxClickRect, opt, checkbox)
    _click(checkbox, hit.center())


# ---- hover peeks ----
def test_hovering_a_rail_button_peeks_and_leaving_hides_it(win: ViewerWindow):
    button = win.rail.buttons["data"]
    _hover(button)
    assert win.rail.peeking == "data" and win.rail.peek.isVisible()
    assert "demo" in win.rail.peek.text() and "Format: synthetic" in win.rail.peek.text()
    _hover(button, inside=False)
    assert win.rail.peeking is None and not win.rail.peek.isVisible()


def test_each_peek_summarises_its_flyout(win: ViewerWindow):
    texts = {}
    for key, button in win.rail.buttons.items():
        _hover(button)
        texts[key] = win.rail.peek.text()
        _hover(button, inside=False)
    assert "Scanner:" in texts["info"] and "TOF: yes, 5 bins" in texts["info"]
    assert "Colour map: viridis" in texts["display"]
    assert "TOF profile: shown" in texts["settings"] and "fps" in texts["settings"]


def test_the_peek_floats_beside_the_rail_without_resizing_anything(win: ViewerWindow):
    before = (win.size(), win.pane.glw.size())
    button = win.rail.buttons["info"]
    _hover(button)
    peek = win.rail.peek
    rail_right = win.rail.mapTo(win, QtCore.QPoint(win.rail.width(), 0)).x()
    assert peek.mapTo(win, QtCore.QPoint(0, 0)).x() > rail_right
    assert abs(peek.mapTo(win, QtCore.QPoint(0, 0)).y() - button.mapTo(win, QtCore.QPoint(0, 0)).y()) <= 1
    assert (win.size(), win.pane.glw.size()) == before
    _hover(button, inside=False)


def test_a_peek_follows_the_data_while_it_shows(win: ViewerWindow):
    _hover(win.rail.buttons["info"])
    win.vm.load(non_tof_source())
    QtWidgets.QApplication.processEvents()
    assert "TOF: no" in win.rail.peek.text()


def test_no_peek_for_the_pinned_flyout(win: ViewerWindow):
    win.rail.buttons["display"].click()
    _hover(win.rail.buttons["display"])
    assert win.rail.peeking is None and not win.rail.peek.isVisible()
    _hover(win.rail.buttons["data"])  # the other buttons still peek
    assert win.rail.peeking == "data"


def test_opening_a_flyout_hides_the_peek(win: ViewerWindow):
    _hover(win.rail.buttons["data"])
    win.rail.buttons["data"].click()
    assert win.rail.open_flyout == "data" and not win.rail.peek.isVisible()


# ---- click pins; Esc or a click elsewhere closes ----
def test_esc_closes_the_open_flyout(win: ViewerWindow):
    win.rail.buttons["display"].click()
    win.cmap_control.setFocus()
    _press(win.cmap_control, Key.Key_Escape)
    assert win.rail.open_flyout is None and win.rail.flyouts.isHidden()


def test_esc_closes_the_flyout_wherever_the_focus_is(win: ViewerWindow):
    win.rail.buttons["settings"].click()
    win.dim_controls["tof"].play_button.setFocus()
    _press(win.dim_controls["tof"].play_button, Key.Key_Escape)
    assert win.rail.open_flyout is None


def test_a_click_elsewhere_closes_the_flyout(win: ViewerWindow):
    win.rail.buttons["data"].click()
    _click(win.pane.glw.viewport())
    assert win.rail.open_flyout is None


def test_clicks_inside_the_flyout_keep_it_open(win: ViewerWindow):
    win.rail.buttons["display"].click()
    _click_checkbox(win.log_switch)
    assert win.rail.open_flyout == "display" and win.vm.pane.log_display
    _click(win.rail.pages["display"])  # on the card's background
    assert win.rail.open_flyout == "display"


def test_without_an_open_flyout_esc_and_clicks_do_nothing_to_the_rail(win: ViewerWindow):
    seen = []
    win.rail.flyoutChanged.connect(seen.append)
    _click(win.pane.glw.viewport())
    _press(win.dim_controls["tof"].play_button, Key.Key_Escape)
    assert seen == [] and win.rail.open_flyout is None


# ---- keyboard ----
def test_every_rail_button_takes_keyboard_focus_and_has_a_description(win: ViewerWindow):
    for button in win.rail.buttons.values():
        assert button.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus
        assert button.accessibleName() and button.accessibleDescription()


def test_focusing_a_rail_button_peeks(win: ViewerWindow):
    button = win.rail.buttons["info"]
    button.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    QtWidgets.QApplication.processEvents()
    assert win.rail.peeking == "info"


@pytest.mark.parametrize("key", [Key.Key_Return, Key.Key_Space])
def test_enter_or_space_on_a_focused_rail_button_opens_its_flyout_and_focuses_it(win: ViewerWindow, key):
    button = win.rail.buttons["data"]
    button.setFocus()
    _press(button, key)
    assert win.rail.open_flyout == "data"
    assert not win.vm.pane.playing  # Space went to the button, not to Play
    assert win.rail.flyouts.isAncestorOf(need(QtWidgets.QApplication.focusWidget()))


def test_esc_gives_the_focus_back_to_the_rail_button(win: ViewerWindow):
    button = win.rail.buttons["display"]
    button.setFocus()
    _press(button, Key.Key_Return)
    focus = QtWidgets.QApplication.focusWidget()
    _press(focus, Key.Key_Escape)
    assert win.rail.open_flyout is None and QtWidgets.QApplication.focusWidget() is button


def test_a_mouse_click_on_a_rail_button_does_not_move_the_focus_into_the_flyout(win: ViewerWindow):
    _click(win.rail.buttons["data"])
    assert win.rail.open_flyout == "data"
    assert not win.rail.flyouts.isAncestorOf(need(QtWidgets.QApplication.focusWidget()))


# ---- the flyouts' content ----
def test_data_flyout_lists_recent_files_and_opens_them(win: ViewerWindow):
    assert win.recent_buttons == [] and not win.no_recent_label.isHidden()
    win.vm.load("/scans/first.hs")
    replaced = win.recent_buttons[0]
    win.vm.load("/scans/second.npz")
    assert replaced.isHidden()
    assert [b.text() for b in win.recent_buttons] == ["second.npz", "first.hs"]
    assert win.recent_buttons[1].toolTip() == str(Path("/scans/first.hs").absolute()) and win.no_recent_label.isHidden()
    win.recent_buttons[1].click()
    assert win.vm.source_path == str(Path("/scans/first.hs").absolute())
    assert [b.text() for b in win.recent_buttons] == ["first.hs", "second.npz"]


def test_recent_files_with_the_same_name_have_different_buttons(win: ViewerWindow):
    paths = [str(Path(f"/scans/{folder}/scan.hs").absolute()) for folder in ("first", "second")]
    for path in paths:
        win.vm.load(path)
    assert [b.full_text for b in win.recent_buttons] == [str(Path("second/scan.hs")), str(Path("first/scan.hs"))]
    win.vm.load("/scans/other.hs")
    win.recent_buttons[2].click()
    assert win.vm.source_path == paths[0] and win.recent_buttons[0].toolTip() == paths[0]
    assert win.recent_buttons[0].accessibleName() == f"Open recent file {paths[0]}"


def test_long_warnings_from_stir_fit_in_the_metadata_flyout(win: ViewerWindow):
    source = small_demo()
    long = "'inner ring diameter (cm)' (99) is expected to be 81.02000122070314 or_a_word_that_is_33_characters_x."
    path = "/scans/a_long_folder_name_that_is_not_wrapped/scan.hs"
    source.info = dataclasses.replace(source.info, path=path, warnings=(long, "short"))
    win.vm.load(source)
    text = win.info_view.toPlainText()
    assert f"Source:      {path}\n" in text  # the other lines stay as they are
    shown = text.partition("STIR's warnings:\n")[2].partition("\n\n")[0].split("\n")
    assert max(map(len, shown)) <= 33 and shown[-1] == "- short"
    assert [line[:2] for line in shown] == ["- "] + ["  "] * (len(shown) - 2) + ["- "]
    assert "".join("".join(shown[:-1]).split()) == "-" + "".join(long.split())


def test_space_plays_after_a_recent_file_is_opened_with_the_keyboard(win: ViewerWindow):
    win.vm.load("/scans/first.hs")
    win.vm.load("/scans/second.npz")
    win.activateWindow()
    for index in (1, 0):  # the list changes, and it does not: the file is first already
        win.rail.buttons["data"].setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        _press(win.rail.buttons["data"], Key.Key_Space)
        assert win.rail.open_flyout == "data"
        win.recent_buttons[index].setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        _press(win.recent_buttons[index], Key.Key_Space)
        assert win.vm.source_path == str(Path("/scans/first.hs").absolute())
        assert QtWidgets.QApplication.focusWidget() is win.pages
        _press(win.pages, Key.Key_Space)
        assert win.vm.pane.playing and win.palette_tokens is DARK
        _press(win.pages, Key.Key_Space)
        _press(win.pages, Key.Key_Escape)


def test_a_file_opened_another_way_takes_the_focus_off_the_recent_files(win: ViewerWindow):
    win.vm.load("/scans/first.hs")
    win.rail.open("data")
    win.recent_buttons[0].setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    win.vm.load("/scans/second.npz")
    assert win.focusWidget() is win.pages


def test_the_focus_stays_on_a_recent_file_that_cannot_be_opened(win: ViewerWindow, monkeypatch: pytest.MonkeyPatch):
    win.vm.load("/scans/first.hs")
    win.rail.open("data")
    button = win.recent_buttons[0]
    button.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    monkeypatch.setattr(win.vm, "_factory", lambda _path: 1 / 0)
    _press(button, Key.Key_Space)
    assert win.vm.error and win.focusWidget() is button


def test_space_opens_the_colour_map_list(win: ViewerWindow):
    win.rail.open("display")
    win.activateWindow()
    combo = win.cmap_control._combo
    combo.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    _press(combo, Key.Key_Space)
    assert combo.view().isVisible() and not win.vm.pane.playing
    _press(combo.view(), Key.Key_Down)
    _press(combo.view(), Key.Key_Return)
    assert not combo.view().isVisible() and win.vm.pane.colormap == win.cmap_control.options.value_at(1)


def test_the_controls_of_the_flyouts_have_names_for_screen_readers(win: ViewerWindow):
    captions = {label.buddy(): label.text() for label in win.rail.flyouts.findChildren(QtWidgets.QLabel)}
    kinds = (QtWidgets.QLineEdit, QtWidgets.QComboBox, QtWidgets.QAbstractSpinBox, QtWidgets.QPlainTextEdit)
    boxes = [w for w in win.rail.flyouts.findChildren(QtWidgets.QWidget) if isinstance(w, kinds)]
    boxes = [w for w in boxes if not isinstance(w.parentWidget(), QtWidgets.QAbstractSpinBox)]  # its inner text field
    names = {w.accessibleName() or captions.get(w) for w in boxes}
    assert names == {"Path of the file to open", "Metadata", "Colour map", "Animation speed"}


def test_data_flyout_shows_the_stir_status_and_checks_it_again_when_opened(win: ViewerWindow):
    assert win.stir_state.text() == "Not available" and "Install it" in win.stir_label.text()
    win.vm._stir_probe = lambda: (True, "STIR found in /opt/stir")
    win.rail.open("data")
    assert win.stir_state.text() == "Available" and win.stir_label.text() == "STIR found in /opt/stir"


WINDOWS_STATUS = (
    r"STIR found in C:\Users\maria.gonzalez\AppData\Local\miniforge3\envs\stir-6.5\Lib\site-packages"
    " (saved setting); loaded when a file needs it"
)


@pytest.mark.parametrize(
    "status",
    [WINDOWS_STATUS, "STIR loaded from C:\\" + "a_folder_name_that_is_wider_than_the_flyout_" * 2 + "\\stir"],
    ids=["windows-path", "long-folder-name"],
)
def test_the_whole_path_of_the_stir_in_use_fits_in_the_data_flyout(win: ViewerWindow, status: str):
    win.vm._stir_probe = lambda: (True, status)
    win.rail.open("data")
    QtWidgets.QApplication.processEvents()
    label = win.stir_label
    assert label.text().replace("\u200b", "") == status
    needed = label.fontMetrics().boundingRect(0, 0, label.width(), 2000, QtCore.Qt.TextFlag.TextWordWrap, label.text())
    assert needed.width() <= label.width() and needed.height() <= label.height()


def _copy_with_keys(label: QtWidgets.QLabel) -> None:
    label.setSelection(0, len(label.text()))
    QtTest.QTest.keySequence(label, QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy))


def _choose_in_menu(label: QtWidgets.QLabel, text: str, can_copy: bool) -> None:
    where = label.rect().center()
    event = QtGui.QContextMenuEvent(QtGui.QContextMenuEvent.Reason.Mouse, where, label.mapToGlobal(where))
    QtWidgets.QApplication.sendEvent(label, event)
    menu = label.findChild(QtWidgets.QMenu)
    assert isinstance(menu, QtWidgets.QMenu)
    actions = {action.text(): action for action in menu.actions()}
    assert actions["Copy"].isEnabled() is can_copy  # only with something selected
    actions[text].trigger()
    menu.close()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _copy_with_menu(label: QtWidgets.QLabel) -> None:
    _choose_in_menu(label, "Select All", False)
    _choose_in_menu(label, "Copy", True)


def test_select_all_and_copy_take_the_whole_text_with_emoji_and_line_breaks(win: ViewerWindow):
    status = "Could not check for STIR:\r\nC:\\data\\\U0001f600\U0001f600\\miniforge3\\envs\\stir"
    win.vm._stir_probe = lambda: (True, status)
    win.rail.open("data")
    _copy_with_menu(win.stir_label)
    assert QtWidgets.QApplication.clipboard().text() == status.replace("\r\n", "\n")


def test_only_a_left_click_and_select_all_set_the_text_that_a_middle_click_pastes(win: ViewerWindow, monkeypatch):
    class LinuxClipboard:
        texts: ClassVar[list[tuple[str, QtGui.QClipboard.Mode]]] = []

        def supportsSelection(self) -> bool:
            return True

        def setText(self, text: str, mode: QtGui.QClipboard.Mode) -> None:
            self.texts.append((text, mode))

    win.vm._stir_probe = lambda: (True, WINDOWS_STATUS)
    win.rail.open("data")
    label = win.stir_label
    monkeypatch.setattr(QtGui.QGuiApplication, "clipboard", LinuxClipboard)
    monkeypatch.setattr(label, "selectedText", lambda: label.text())
    monkeypatch.setattr(label, "hasSelectedText", lambda: True)
    QtTest.QTest.mouseClick(label, QtCore.Qt.MouseButton.MiddleButton)
    assert LinuxClipboard.texts == []
    QtTest.QTest.mouseClick(label, QtCore.Qt.MouseButton.LeftButton)
    assert LinuxClipboard.texts == [(WINDOWS_STATUS, QtGui.QClipboard.Mode.Selection)]
    QtTest.QTest.keySequence(label, QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.SelectAll))
    assert LinuxClipboard.texts == [(WINDOWS_STATUS, QtGui.QClipboard.Mode.Selection)] * 2


@pytest.mark.parametrize("copy", [_copy_with_keys, _copy_with_menu], ids=["keys", "menu"])
def test_the_copied_path_of_the_stir_in_use_has_no_invisible_characters(win: ViewerWindow, copy):
    win.vm._stir_probe = lambda: (True, WINDOWS_STATUS)
    win.rail.open("data")
    clipboard = QtWidgets.QApplication.clipboard()
    clipboard.clear()
    win.stir_label.setFocus()
    copy(win.stir_label)
    assert clipboard.text() == WINDOWS_STATUS


def test_display_flyout_has_colour_map_and_log_display(win: ViewerWindow):
    page = win.rail.pages["display"]
    for widget in (win.cmap_control, win.log_switch):
        assert page.isAncestorOf(widget)


def test_the_theme_switch_and_the_view_menu_stay_in_step(win: ViewerWindow):
    win.theme_switch.click()
    assert win.palette_tokens is LIGHT and win.act_light.isChecked()
    win.act_light.setChecked(False)
    assert win.palette_tokens is DARK and win.theme_switch.isChecked()


def test_settings_flyout_hides_and_shows_the_profile_plots(win: ViewerWindow):
    assert win.tof_profile_switch.isChecked() and win.line_profile_switch.isChecked()
    assert not win.pane.plot_column.isHidden()
    width = win.pane.glw.width()
    win.scanner_view_switch.setChecked(False)
    win.tof_profile_switch.setChecked(False)
    QtWidgets.QApplication.processEvents()
    assert not win.vm.pane.show_tof_profile and win.pane.tof_dock.isHidden() and not win.pane.plot_column.isHidden()
    win.line_profile_switch.setChecked(False)
    QtWidgets.QApplication.processEvents()
    assert not win.vm.pane.show_line_profile and win.pane.plot_column.isHidden()
    assert win.pane.glw.width() > width  # the image takes the room
    win.tof_profile_switch.setChecked(True)
    win.line_profile_switch.setChecked(True)
    assert not win.pane.plot_column.isHidden() and not win.pane.tof_dock.isHidden()


def test_the_tof_profile_switch_is_disabled_for_non_tof_data(win: ViewerWindow):
    win.vm.load(non_tof_source())
    assert not win.tof_profile_switch.isEnabled() and win.pane.tof_dock.isHidden()


def test_settings_flyout_lists_the_keyboard_shortcuts(win: ViewerWindow):
    labels = [w.text() for w in win.shortcut_list.findChildren(QtWidgets.QLabel)]
    assert dict(zip(labels[::2], labels[1::2], strict=True)) == {
        "Space": "Play or pause the axis played last",
        "Left / Right": "Step the fixed axis (axial, view or tangential)",
        "Page Up / Page Down": "Next or previous segment",
        "L": "Lock or unlock the colour levels",
        "T": "Collapse TOF, or show it again",
        "F": "Freeze the profiles at the cursor, or release them (like a click on the image)",
        "Esc": "Give up a typed number, else close the flyout, else release the profiles, else close the pop-out",
        "Arrows, + / -, Home": "Rotate, zoom or reset the scanner view, once it is clicked",
    }
    assert win.rail.pages["settings"].isAncestorOf(win.shortcut_list)


def test_every_key_bound_in_the_window_is_in_the_shortcut_list(win: ViewerWindow):
    labels = {w.text() for w in win.shortcut_list.findChildren(QtWidgets.QLabel, "Key")}
    listed = {name for text in labels for name in text.split(" / ")}
    bound = {shortcut.key().toString() for shortcut in win.findChildren(QtGui.QShortcut)}  # Qt's own names
    assert bound == {"Space", "Left", "Right", "PgUp", "PgDown", "L", "T", "F", "Esc"}
    assert {name.replace("Pg", "Page ") for name in bound} <= listed


@pytest.mark.parametrize("key", ["data", "info", "display", "settings"])
def test_a_flyout_is_tall_enough_for_its_wrapped_text(win: ViewerWindow, key):
    """The size hint ignores word-wrapped labels; the shortcut list was cut off behind a scroll bar."""
    win.rail.open(key)
    QtWidgets.QApplication.processEvents()
    scroll = win.rail.flyouts.currentWidget()
    assert isinstance(scroll, QtWidgets.QScrollArea)
    assert scroll.verticalScrollBar().maximum() == 0, key


def test_a_rail_on_its_own_peeks_only_once_placed(app: QtWidgets.QApplication):
    rail = IconRail()
    rail.add_flyout("a", "A", "Alpha", "tip", peek=lambda: "alpha")
    rail.add_flyout("b", "B", "Beta", "tip")  # no peek
    rail.show_peek("a")
    assert rail.peeking is None  # no window to float in yet
    host = QtWidgets.QWidget()
    QtWidgets.QHBoxLayout(host).addWidget(rail)
    host.show()
    rail.show_peek("a")
    assert rail.peeking == "a" and rail.peek.text() == "alpha"
    rail.show_peek("b")
    assert rail.peeking is None
    host.close()


def test_a_hidden_window_does_not_leave_its_watcher_on_the_application(app: QtWidgets.QApplication):
    """The Esc/click watcher is application-wide: a closed window must not leave it behind, where it would
    see every event of the next window while this one's widgets are torn down."""
    rail = IconRail()
    rail.add_flyout("a", "A", "Alpha", "tip")
    host = QtWidgets.QWidget()
    QtWidgets.QHBoxLayout(host).addWidget(rail)
    host.show()
    rail.open("a")
    assert rail.watching_app
    host.close()
    assert not rail.watching_app and rail.open_flyout == "a"  # the flyout comes back with the window
    host.show()
    assert rail.watching_app
    rail.open(None)
    assert not rail.watching_app
    host.close()
    rail.open("a")  # opened while hidden: nothing to watch
    assert not rail.watching_app
    host.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_long_file_names_stay_recognisable_in_the_data_flyout_and_its_peek(win: ViewerWindow):
    name = "patient_0123_FDG_listmode_scatter_corrected_attenuation_corrected_frame"
    for end in ("_v1.hs", "_v2.hs", "_A&B.hs"):
        win.vm.load(f"/scans/{name}{end}")
    win.rail.open("data")
    QtWidgets.QApplication.processEvents()
    texts = [b.text() for b in win.recent_buttons]
    assert texts[0].endswith("A&&B.hs") and texts[1].endswith("_v2.hs") and texts[2].endswith("_v1.hs")
    for button in win.recent_buttons:
        assert "\u2026" in button.text() and button.text().startswith("patient")
        assert button.fontMetrics().horizontalAdvance(button.text().replace("&&", "&")) <= button.width()
    win.rail.open(None)
    win.rail.show_peek("data")
    peek = win.rail.peek
    widest = peek.fontMetrics().boundingRect(0, 0, peek.width(), 2000, QtCore.Qt.TextFlag.TextWordWrap, peek.text())
    assert f"{name}_A&B.hs" in peek.text().replace("\u200b", "") and widest.width() <= peek.width()


def _wheel_down(win: ViewerWindow, widget: QtWidgets.QWidget) -> None:
    """As from the mouse: only such an event goes on to the parent, and gives the focus to who wants it."""
    at = QtCore.QPointF(widget.mapTo(win, widget.rect().center()))
    assert QtCore.QRectF(win.rect()).contains(at)
    QtTest.QTest.wheelEvent(win.windowHandle(), at, QtCore.QPoint(0, -120))
    QtWidgets.QApplication.processEvents()


@pytest.mark.skipif(
    QtCore.QLibraryInfo.version() < QtCore.QVersionNumber(6, 8), reason="QTest.wheelEvent came with 6.8"
)
@pytest.mark.parametrize("flyout", ["settings", "display"])
def test_the_wheel_scrolls_a_flyout_and_changes_only_a_focused_control(win: ViewerWindow, flyout):
    """In a low window the flyout scrolls, and the control under the pointer changed instead (#320)."""
    pane = win.vm.pane
    controls: dict[str, tuple[QtWidgets.QWidget, Callable[[], object]]] = {
        "settings": (win.fps_spin, lambda: pane.fps),
        "display": (win.cmap_control._combo, lambda: pane.colormap),
    }
    control, value = controls[flyout]
    win.rail.pages[flyout].body.addSpacing(win.height())  # it scrolls, whatever the size of the test window
    win.rail.open(flyout)
    QtWidgets.QApplication.processEvents()
    scroll = win.rail.flyouts.currentWidget()
    assert isinstance(scroll, QtWidgets.QScrollArea)
    bar = scroll.verticalScrollBar()
    assert bar.maximum() > 0 and bar.value() == 0
    before = value()
    for _ in range(2):
        _wheel_down(win, control)
        assert value() == before and not control.hasFocus()
    assert bar.value() > 0

    control.setFocus()
    assert control.hasFocus()
    bar.setValue(0)
    _wheel_down(win, control)
    assert value() != before and bar.value() == 0


def test_a_tag_in_a_file_name_is_shown_as_it_is(win: ViewerWindow):
    win.vm.load("/scans/s<b>1</b>.hs")
    win.rail.show_peek("data")
    for label in (win.rail.peek, win.loaded_label):
        assert label.textFormat() is QtCore.Qt.TextFormat.PlainText
    assert "s&lt;b&gt;1" in win.recent_buttons[0].toolTip()


def test_the_theme_can_be_changed_before_any_data_is_loaded(app: QtWidgets.QApplication):
    window = ViewerWindow(ViewerViewModel(_factory))
    assert window.theme_switch.isEnabled()
    assert not window.cmap_control.isEnabled() and not window.log_switch.isEnabled()
    window.close()


STIR_PATHS = {
    "linux": "/home/maria.gonzalez/data/miniforge3/envs/stir-6.5/lib/python3.12/site-packages",
    "windows": "C:\\Users\\maria.gonzalez\\AppData\\Local\\miniforge3\\envs\\stir-6.5\\Lib\\site-packages",
}


@pytest.mark.parametrize("path", STIR_PATHS.values(), ids=STIR_PATHS)
def test_a_long_stir_text_leaves_no_empty_space_in_its_flyout(win: ViewerWindow, path: str):
    """#369: the size hint of wrapped text assumes a narrower label, which made the flyout too tall."""
    win.rail.open("data")
    win.stir_label.setText(breakable(f"STIR 6.5.0 from {path}"))
    QtWidgets.QApplication.processEvents()
    page = win.rail.pages["data"]
    assert win.rail.flyouts.height() == page.heightForWidth(page.width()) + 2 < page.sizeHint().height()
    title = page.title_label
    assert title.height() <= title.heightForWidth(title.width()) + 2
    assert win.stir_label.height() >= win.stir_label.heightForWidth(win.stir_label.width())  # nothing cut off


@pytest.mark.parametrize("path", STIR_PATHS.values(), ids=STIR_PATHS)
def test_a_long_stir_text_is_whole_when_its_flyout_is_first_opened(win: ViewerWindow, path: str):
    """#458: the page kept the places worked out before its controls had their stylesheet."""
    win.stir_label.set_message(f"STIR 6.5.0 found in {path}")
    QtWidgets.QApplication.processEvents()
    page = win.rail.pages["data"]
    for _ in range(2):  # the first time, and again
        win.rail.open("data")
        height = win.rail.flyouts.height()
        QtWidgets.QApplication.processEvents()
        assert win.rail.flyouts.height() == height == page.heightForWidth(page.width()) + 2
        assert win.stir_label.height() >= win.stir_label.heightForWidth(win.stir_label.width())
        win.rail.open(None)


def test_a_flyout_whose_height_does_not_depend_on_its_width_gets_its_size_hint(win: ViewerWindow, monkeypatch):
    page = win.rail.pages["display"]
    monkeypatch.setattr(page, "heightForWidth", lambda _width: -1)
    win.rail.open("display")
    assert win.rail.flyouts.height() == page.sizeHint().height() + 2
