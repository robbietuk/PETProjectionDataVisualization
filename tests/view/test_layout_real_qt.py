# SPDX-License-Identifier: Apache-2.0
"""The window layout of #36 (phase 1): icon rail with flyouts, a large image, the plot column and the
slice toolbar. Real PySide6 + pyqtgraph, offscreen."""

import os
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6 import QtCore, QtWidgets

from fakes import non_tof_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.sources.array_source import ArraySource
from pet_projection_data_visualization.view.pane import PROFILE_HEIGHT, ProjectionDataPane
from pet_projection_data_visualization.view.rail import IconRail
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import (
    ImageType,
    LineMode,
    ProjectionPaneViewModel,
    TofDisplay,
    ViewerViewModel,
)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    w.resize(1320, 840)
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.rail.open(None)
    w.close()
    w.deleteLater()  # gone now, not at the next module's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _global_rect(widget):
    top_left = widget.mapTo(widget.window(), widget.rect().topLeft())
    return top_left.x(), top_left.y(), widget.width(), widget.height()


def test_rail_has_the_four_flyouts_all_closed_at_start(win: ViewerWindow):
    assert list(win.rail.buttons) == ["data", "info", "display", "settings"]
    assert win.rail.open_flyout is None and win.rail.flyouts.isHidden()
    for button in win.rail.buttons.values():
        assert button.accessibleDescription() and button.accessibleName() and button.focusPolicy() != 0


def test_clicking_a_rail_button_pins_its_flyout_and_clicking_again_closes_it(
    win: ViewerWindow, app: QtWidgets.QApplication
):
    win.rail.buttons["display"].click()
    app.processEvents()
    assert win.rail.open_flyout == "display" and win.log_switch.isVisible() and win.cmap_control.isVisible()
    assert win.rail.buttons["display"].isChecked()
    win.rail.buttons["data"].click()  # another one replaces it
    app.processEvents()
    assert win.rail.open_flyout == "data" and win.path_edit.isVisible() and not win.log_switch.isVisible()
    assert not win.rail.buttons["display"].isChecked()
    win.rail.buttons["data"].click()
    app.processEvents()
    assert win.rail.open_flyout is None and win.rail.flyouts.isHidden() and not win.rail.buttons["data"].isChecked()


def test_a_flyout_floats_beside_the_rail_without_resizing_anything(win: ViewerWindow, app: QtWidgets.QApplication):
    before = (win.size(), win.pane.glw.size())
    for key in win.rail.pages:
        win.rail.open(key)
        app.processEvents()
        assert (win.size(), win.pane.glw.size()) == before, key
        fly_x, fly_y, _, fly_h = _global_rect(win.rail.flyouts)
        rail_x, rail_y, rail_w, _ = _global_rect(win.rail)
        assert fly_x > rail_x + rail_w and fly_y == rail_y and fly_h > 0
        _, root_y, _, root_h = _global_rect(need(win.centralWidget()))  # it starts below the menu bar
        assert fly_y + fly_h <= root_y + root_h
    win.rail.open(None)


def test_every_old_card_control_has_a_home(win: ViewerWindow):
    """Nothing is lost: each control of the old left column is in a flyout or in the toolbar."""
    flyout = {key: win.rail.pages[key] for key in win.rail.pages}
    assert flyout["data"].isAncestorOf(win.path_edit)
    assert flyout["info"].isAncestorOf(win.info_view)
    for w in (win.cmap_control, win.log_switch):
        assert flyout["display"].isAncestorOf(w)
    for w in (win.level_control, win.global_button, *win.level_edits.values()):  # in the row under the image
        assert win.pane.level_panel.isAncestorOf(w) and w.isVisible()
    assert flyout["settings"].isAncestorOf(win.fps_spin)
    assert flyout["settings"].isAncestorOf(win.play_mode_control)
    for w in (win.mode_control, win.tof_mode_control, *win.dim_controls.values()):
        assert win.toolbar.isAncestorOf(w)


def test_the_image_is_the_largest_part_and_the_toolbar_is_under_it(win: ViewerWindow):
    _, img_y, img_w, img_h = _global_rect(win.pane.glw)
    _, bar_y, bar_w, bar_h = _global_rect(win.toolbar)
    _, _, rail_w, _ = _global_rect(win.rail)
    _, _, col_w, _ = _global_rect(win.pane.plot_column)
    assert bar_y >= img_y + img_h  # the toolbar is under the image
    assert img_w > max(rail_w, col_w) and img_w * img_h > bar_w * bar_h
    assert img_w * img_h > 0.3 * need(win.centralWidget()).width() * need(win.centralWidget()).height()


def test_the_window_fits_a_laptop_screen(win: ViewerWindow, app: QtWidgets.QApplication):
    """On Windows the window could not get narrower than ~1560 px (the native style's wide push buttons and a
    long dock title), so it grew past the 1320 px it was given and the image lost its share."""
    assert win.minimumSizeHint().width() <= 1320
    assert win.width() == 1320
    before = win.minimumSizeHint().width()
    win.pane.tof_dock.set_title("TOF profile of the frozen LOR (click or Esc releases)")  # a long title wraps
    app.processEvents()
    assert win.minimumSizeHint().width() <= before
    assert win.width() == 1320


def test_the_toolbar_is_no_taller_than_its_rows(win: ViewerWindow):
    """Three stacked rows (segment, fixed axis, TOF) must not eat the image (Windows' taller widgets did):
    the toolbar is its rows plus slim padding, and the TOF row with its Bin | Sum | Mean | Max is no
    taller than a row without it."""
    from pet_projection_data_visualization.view.window import TOOLBAR_PAD, TOOLBAR_ROW_SPACING

    rows = [c for c in win.dim_controls.values() if c.isVisible()]
    assert len(rows) == 3 and win.dim_controls["tof"] in rows
    rows_height = sum(c.height() for c in rows) + TOOLBAR_ROW_SPACING * (len(rows) - 1)
    frame = 2 * win.toolbar.frameWidth()
    assert win.toolbar.height() <= rows_height + 2 * TOOLBAR_PAD + frame + 2
    plain = win.dim_controls["segment"].height()
    assert win.dim_controls["tof"].height() <= plain + 2
    font_height = win.dim_controls["segment"].fontMetrics().height()
    assert plain <= font_height + 14  # compact: the spin box and buttons have little padding


def test_the_tof_plot_is_in_the_plot_column_right_of_the_image(win: ViewerWindow):
    assert win.pane.plot_column.isAncestorOf(win.pane.tof_plot)
    img_x, _, img_w, _ = _global_rect(win.pane.glw)
    col_x, _, _, _ = _global_rect(win.pane.plot_column)
    assert col_x >= img_x + img_w


def test_the_tof_plot_fits_its_narrow_column_with_a_long_lor_title(win: ViewerWindow, app: QtWidgets.QApplication):
    """A long plot title once set a minimum width wider than the column, so bins were cut off."""
    win.vm.pane.hover_at(0.0, 3.0)
    app.processEvents()
    assert "tangential" in win.pane.tof_title.text()
    plot = win.pane.tof_plot
    first, last = need(win.vm.pane.tof_range)
    area = plot.curve_area()
    assert plot.rect().contains(area.toAlignedRect())
    assert area.left() <= plot.place_of(first, 0).x() and plot.place_of(last, 0).x() <= area.right()  # all bins


def test_segment_buttons_leave_room_for_their_bold_checked_label(win: ViewerWindow):
    from PySide6 import QtGui

    for control in (win.mode_control, win.tof_mode_control):
        for button in control._buttons:
            bold = QtGui.QFont(button.font())
            bold.setBold(True)
            assert button.width() >= QtGui.QFontMetrics(bold).horizontalAdvance(button.text()), button.text()


def test_the_toolbar_stacks_before_the_sliders_get_too_short_to_aim_at(win: ViewerWindow, app: QtWidgets.QApplication):
    for source in (small_demo(), non_tof_source()):
        win.vm.load(source)
        for width in range(960, 1400, 20):  # from half of a 1920 px screen
            win.resize(width, 840)
            for _ in range(4):
                app.processEvents()
            assert win.width() == width
            lengths = [row._slider.width() for row in win.dim_controls.values() if row.isVisible()]
            assert min(lengths) >= 150, f"{lengths} at {width} px"


def test_non_tof_data_hides_the_tof_plot_and_no_plots_hide_the_column(win: ViewerWindow, app: QtWidgets.QApplication):
    win.vm.load(non_tof_source())
    app.processEvents()
    assert win.pane.tof_dock.isHidden() and win.dim_controls["tof"].isHidden()
    assert win.pane.line_dock.isVisible() and win.pane.overlay_switch.isHidden()  # no TOF bins to overlay
    before = win.pane.glw.width()
    win.scanner_view_switch.setChecked(False)
    win.line_profile_switch.setChecked(False)  # no plot left to show: the image takes the room
    app.processEvents()
    assert win.pane.plot_column.isHidden() and win.pane.glw.width() > before
    win.line_profile_switch.setChecked(True)


def test_opening_a_flyout_keeps_the_pane_working(win: ViewerWindow, app: QtWidgets.QApplication):
    win.rail.open("display")
    app.processEvents()
    win.log_switch.setChecked(True)
    assert win.vm.pane.log_display and win.pane.img.image is not None


def test_rail_rejects_unknown_flyouts(app: QtWidgets.QApplication):
    rail = IconRail()
    rail.add_flyout("a", "A", "Alpha", "tip")
    seen = []
    rail.flyoutChanged.connect(seen.append)
    rail.toggle("a")
    rail.toggle("a")
    assert seen == ["a", None]
    with pytest.raises(KeyError):
        rail.open("b")


def test_a_pane_can_be_built_on_its_own(app: QtWidgets.QApplication):
    """The pane needs only its own view model: the window is not involved (several panes later, #20)."""
    from pet_projection_data_visualization.model import ProjDataset

    vm = ProjectionPaneViewModel()
    pane = ProjectionDataPane(vm)
    vm.show_dataset(ProjDataset(small_demo()))
    assert need(pane.img.image).shape == (12, 15) and "demo" in pane.title_label.text()
    assert pane.chips.texts() and pane.metrics.pairs()
    vm.hover_at(0.0, 3.0)
    assert pane.readout.text()
    pane.close()


def test_the_tests_have_fonts(app: QtWidgets.QApplication):
    """Without fonts Qt draws every character as the same wide box, and every width checked here is wrong
    (tests/conftest.py points Qt at the system's fonts on Windows)."""
    from PySide6 import QtGui

    metrics = QtGui.QFontMetrics(app.font())
    assert metrics.horizontalAdvance("iiii") < metrics.horizontalAdvance("WWWW"), "Qt found no fonts"


def test_space_plays_right_after_start_up_and_no_peek_covers_the_title(win: ViewerWindow, app: QtWidgets.QApplication):
    """Review finding: the Data button had the focus at start-up, so Space opened its flyout."""
    from PySide6 import QtTest

    assert win.focusWidget() is not None and win.focusWidget() not in win.rail.buttons.values()
    assert win.rail.peeking is None and not win.rail.peek.isVisible()
    QtTest.QTest.keyClick(win.focusWidget(), QtCore.Qt.Key.Key_Space)
    app.processEvents()
    assert win.vm.pane.playing and win.rail.open_flyout is None
    win.vm.pane.set_playing(False)
    button = win.rail.buttons["display"]  # a mouse click does not take the focus either
    for _ in range(2):
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
    QtTest.QTest.keyClick(win.focusWidget(), QtCore.Qt.Key.Key_Space)
    app.processEvents()
    assert win.vm.pane.playing and win.rail.open_flyout is None


def test_the_window_fits_a_short_screen_and_does_not_grow_with_the_plots(
    win: ViewerWindow, app: QtWidgets.QApplication
):
    """Review finding: the two stacked plots made the window at least 761 px high, and a caption made it grow."""
    win.resize(1100, 640)
    app.processEvents()
    assert win.height() == 640
    im = win.vm.pane.image
    win.vm.pane.hover_at(need(im).x0 + need(im).width / 2, need(im).y0 + need(im).height / 2)
    win.tof_mode_control._buttons[1].click()  # Sum: the context caption appears
    app.processEvents()
    assert win.height() == 640


def test_space_works_the_controls_of_a_flyout(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtTest

    win.rail.open("settings", focus=True)
    box = win.focusWidget()
    assert box is win.settings_button  # the first one
    box = win.tof_profile_switch
    box.setFocus()
    QtTest.QTest.keyClick(box, QtCore.Qt.Key.Key_Space)
    app.processEvents()
    assert not win.vm.pane.show_tof_profile and not win.vm.pane.playing
    _loop, bounce = win.play_mode_control._buttons
    bounce.setFocus()
    QtTest.QTest.keyClick(bounce, QtCore.Qt.Key.Key_Space)
    app.processEvents()
    assert bounce.isChecked() and not win.vm.pane.playing
    win.rail.open(None)
    overlay = win.pane.overlay_switch  # a check box outside the flyouts
    overlay.setFocus()
    QtTest.QTest.keyClick(overlay, QtCore.Qt.Key.Key_Space)
    app.processEvents()
    assert win.vm.pane.show_tof_overlay and not win.vm.pane.playing


def test_space_presses_the_button_reached_with_tab(win: ViewerWindow, app: QtWidgets.QApplication):
    """Review finding: Space on the segment row's play button played the TOF bins, and Enter did nothing."""
    from PySide6 import QtTest

    row, vm = win.dim_controls["segment"], win.vm.pane

    def space_on(widget):
        widget.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
        QtTest.QTest.keyClick(widget, QtCore.Qt.Key.Key_Space)
        app.processEvents()

    space_on(row.play_button)
    assert vm.play_axis == "segment"
    space_on(row.play_button)
    assert not vm.playing
    before = need(vm._selection).segment
    space_on(row._prev)
    assert need(vm._selection).segment == before - 1 and not vm.playing
    space_on(win.mode_control._buttons[1])
    assert vm.slice_mode is ImageType.VIEWGRAM and not vm.playing


def test_closing_a_flyout_with_the_mouse_leaves_space_to_play(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtTest

    def close_by(widget):
        win.rail.open("data")
        win.path_edit.setFocus()
        QtTest.QTest.mouseClick(widget, QtCore.Qt.MouseButton.LeftButton)
        app.processEvents()
        assert win.rail.open_flyout is None and win.rail.peeking is None
        QtTest.QTest.keyClick(win.focusWidget(), QtCore.Qt.Key.Key_Space)
        app.processEvents()
        assert win.vm.pane.playing and win.rail.open_flyout is None
        win.vm.pane.set_playing(False)

    close_by(win.pane.metrics)  # takes no focus itself
    close_by(win.rail.buttons["data"])


def test_space_plays_after_loading_from_the_empty_page(app: QtWidgets.QApplication):
    from PySide6 import QtTest

    w = ViewerWindow(ViewerViewModel(as_is, demo_factory=small_demo))
    try:
        w.show()
        app.processEvents()
        button = next(b for b in w.empty.findChildren(QtWidgets.QPushButton) if "demo" in b.text())
        button.setFocus()
        QtTest.QTest.keyClick(button, QtCore.Qt.Key.Key_Space)
        app.processEvents()
        assert w.vm.loaded and not w.vm.pane.playing
        QtTest.QTest.keyClick(w.focusWidget(), QtCore.Qt.Key.Key_Space)
        assert w.vm.pane.playing
    finally:
        w._timer.stop()
        w.close()
        w.deleteLater()
        QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _click_on(widget, app: QtWidgets.QApplication):
    from PySide6 import QtTest

    QtTest.QTest.mouseClick(widget, QtCore.Qt.MouseButton.LeftButton)
    app.processEvents()


def _space(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtTest

    QtTest.QTest.keyClick(win.focusWidget(), QtCore.Qt.Key.Key_Space)
    app.processEvents()


def test_clicking_a_button_commits_what_was_typed_and_frees_the_keyboard(
    win: ViewerWindow, app: QtWidgets.QApplication
):
    from PySide6 import QtTest

    edit = win.pane.level_edits["high"]
    edit.setFocus()
    edit.selectAll()
    QtTest.QTest.keyClicks(edit, "50")
    _click_on(win.pane.level_control._buttons[1], app)  # Locked
    assert need(win.vm.pane.levels)[1] == 50.0
    win.dim_controls["axial"]._spin.setFocus()
    _click_on(win.dim_controls["tof"].play_button, app)
    assert win.vm.pane.playing
    _space(win, app)  # pauses: it does not go to the value box
    assert not win.vm.pane.playing


def test_switching_flyouts_with_the_mouse_leaves_space_to_play(win: ViewerWindow, app: QtWidgets.QApplication):
    win.rail.open("data")
    win.path_edit.setFocus()
    _click_on(win.rail.buttons["settings"], app)
    assert win.rail.open_flyout == "settings"
    _space(win, app)
    assert win.vm.pane.playing and win.vm.pane.show_tof_profile


def test_space_on_a_step_button_does_nothing_at_the_end_of_the_axis(win: ViewerWindow, app: QtWidgets.QApplication):
    row, vm = win.dim_controls["segment"], win.vm.pane
    last = vm.dimension("segment").hi
    row._next.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    for _ in range(last - need(vm._selection).segment + 2):
        _space(win, app)
    assert need(vm._selection).segment == last and not vm.playing and win.focusWidget() is row._next


def test_the_scanner_card_does_not_raise_the_windows_minimum_height(win, app):
    app.processEvents()  # without the app's style sheet, the layout only settles in a second round
    with_card = win.minimumSizeHint().height()
    win.scanner_view_switch.setChecked(False)
    app.processEvents()
    assert win.minimumSizeHint().height() == with_card


@pytest.mark.parametrize(
    ("screen", "size"),
    [((1920, 1040), (1320, 840)), ((1366, 728), (1213, 646)), ((1280, 1000), (1136, 840))],
    ids=["desktop", "small laptop", "narrow"],
)
def test_the_first_window_fits_the_screen(app: QtWidgets.QApplication, monkeypatch, screen, size):
    """#317: under 8/9 of the screen in both directions, so that there is room for the title bar."""
    small = SimpleNamespace(availableGeometry=lambda: QtCore.QRect(0, 0, *screen))
    monkeypatch.setattr(ViewerWindow, "screen", lambda _window: small)
    window = ViewerWindow(ViewerViewModel(as_is))
    assert (window.width(), window.height()) == size
    window.close()


@pytest.mark.parametrize("frozen", [False, True])
def test_the_first_window_size_shows_a_large_image_and_every_plot(
    win: ViewerWindow, app: QtWidgets.QApplication, frozen
):
    """The image had a fifth of the window, and the line profile was out of sight (#516)."""
    pane = win.pane
    win.resize(1320, 840)
    if frozen:
        win.vm.pane.click_at(0.0, 3.0)
        win.vm.pane.step("axial", 1)
    for _ in range(5):
        app.processEvents()
    image = pane.plot.vb.sceneBoundingRect()
    assert image.width() * image.height() > 0.26 * win.width() * win.height()
    scroll = pane.plot_column.findChild(QtWidgets.QScrollArea)
    assert isinstance(scroll, QtWidgets.QScrollArea) and scroll.verticalScrollBar().maximum() == 0
    assert all(plot.height() >= PROFILE_HEIGHT for plot in (pane.tof_plot, pane.line_plot))


def test_a_higher_window_gives_every_plot_more_height(win: ViewerWindow, app: QtWidgets.QApplication):
    """The scanner view took all of it, and the profiles stayed as low as they can be."""
    pane, heights = win.pane, []
    for height in (900, 1100):
        win.resize(1440, height)
        for _ in range(5):
            app.processEvents()
        heights.append((pane.scanner_dock.height(), pane.tof_plot.height(), pane.line_plot.height()))
    more = [high - low for low, high in zip(*heights, strict=True)]
    assert all(pixels >= 20 for pixels in more) and more[0] == max(more)


@pytest.mark.parametrize("case", ["mean, frozen on another slice", "free line"])
def test_every_plot_fits_with_the_longest_captions(win: ViewerWindow, app: QtWidgets.QApplication, case):
    vm = win.vm.pane
    if case == "free line":
        vm.set_line_mode(LineMode.FREE)
    else:
        vm.set_slice_mode(ImageType.TANGENTIAL)
        vm.set_tof_mode(TofDisplay.MEAN)
        vm.click_at(4.0, 6.0)
        vm.step("tangential", 1)
    for _ in range(5):
        app.processEvents()
    scroll = win.pane.plot_column.findChild(QtWidgets.QScrollArea)
    assert isinstance(scroll, QtWidgets.QScrollArea) and scroll.verticalScrollBar().maximum() == 0


@pytest.mark.parametrize("width", [1320, 100])  # and as narrow as it gets
def test_a_level_box_shows_the_whole_number(win: ViewerWindow, app: QtWidgets.QApplication, width):
    """Without its first characters it would read as another number."""
    win.resize(width, 840)
    win.vm.pane.set_manual_levels(-1.23457e8, 1.14598e-07)
    for _ in range(5):
        app.processEvents()
    for edit in win.level_edits.values():
        option = QtWidgets.QStyleOptionFrame()
        edit.initStyleOption(option)
        room = edit.style().subElementRect(QtWidgets.QStyle.SubElement.SE_LineEditContents, option, edit).width()
        assert edit.fontMetrics().horizontalAdvance(edit.text()) + 4 <= room, edit.text()  # Qt keeps 2 px at each side


def test_the_image_keeps_a_useful_height_in_the_lowest_window(win: ViewerWindow, app: QtWidgets.QApplication):
    win.resize(1, 1)
    for _ in range(5):
        app.processEvents()
    assert win.pane.plot.vb.sceneBoundingRect().height() >= 90


def test_the_line_profile_controls_are_not_cut_off_beside_a_scroll_bar(win: ViewerWindow, app: QtWidgets.QApplication):
    win.resize(1320, 640)
    for _ in range(5):
        app.processEvents()
    scroll = win.pane.plot_column.findChild(QtWidgets.QScrollArea)
    assert isinstance(scroll, QtWidgets.QScrollArea) and scroll.verticalScrollBar().maximum() > 0
    for control in (win.pane.overlay_switch, *win.pane.line_mode_control._buttons):
        assert control.width() >= control.sizeHint().width() - 1


def test_the_picture_keeps_its_height_from_slice_to_slice_in_a_narrow_window(app: QtWidgets.QApplication):
    """#457: long numbers under the picture took a second row, and short ones gave it back."""
    scale = np.array([1, -1.23456e30, 0, 123.456], np.float32)  # one per axial position
    counts = np.random.default_rng(1).poisson(3, (16, 4, 24)).astype(np.float32)
    vm = ViewerViewModel(as_is)
    window = ViewerWindow(vm)
    assert vm.load(ArraySource({0: counts * scale[None, :, None]}))
    window.show()
    for width in range(560, 960, 40):
        window.resize(width, 840)
        app.processEvents()
        heights = set()
        for axial in range(len(scale)):
            vm.pane.set_value("axial", axial)
            for _ in range(3):
                app.processEvents()
            heights.add(window.pane.glw.height())
        assert len(heights) == 1, width
    window.close()
