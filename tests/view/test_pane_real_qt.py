# SPDX-License-Identifier: Apache-2.0
"""The projection data pane of #36 in real PySide6 + pyqtgraph, offscreen: the level controls beside the
colour bar and the readout overlay (phase 4)."""

import os

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from fakes import non_tof_source, small_demo
from helpers import as_is, lock_global_range, need
from pet_projection_data_visualization.app import write_file
from pet_projection_data_visualization.model import GeometryNote
from pet_projection_data_visualization.view.colour_maps import colormap
from pet_projection_data_visualization.view.scanner_view import MIN_HEIGHT
from pet_projection_data_visualization.view.styling import hide_title, show_title
from pet_projection_data_visualization.view.theme import DARK, LIGHT, Palette, contrast_ratio
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import (
    COLORMAP_OPTIONS,
    Camera,
    ImageType,
    LevelMode,
    LineMode,
    TofDisplay,
    ViewerViewModel,
    formatting,
)


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def win(app: QtWidgets.QApplication):
    vm = ViewerViewModel(as_is, write_file=write_file)
    w = ViewerWindow(vm)
    vm.load(small_demo())
    w.resize(1320, 840)
    w.show()
    app.processEvents()
    yield w
    w._timer.stop()
    w.rail.open(None)
    w.close()
    w.deleteLater()  # gone now, not at some later test's processEvents()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _rect_in(widget, ancestor):
    top_left = widget.mapTo(ancestor, widget.rect().topLeft())
    return top_left.x(), top_left.y(), widget.width(), widget.height()


def test_the_level_controls_are_in_one_row_under_the_image(win: ViewerWindow):
    pane = win.pane
    glw_x, glw_y, glw_w, glw_h = _rect_in(pane.glw, win)
    _, panel_y, panel_w, panel_h = _rect_in(pane.level_panel, win)
    assert panel_y >= glw_y + glw_h and panel_w == glw_w and panel_h < 40
    hist_right = pane.glw.mapFromScene(pane.hist.sceneBoundingRect()).boundingRect().right()
    assert hist_right >= 0.8 * pane.glw.width()  # the colour bar is the right edge of the plot area
    row = (pane.level_control, pane.level_edits["low"], pane.level_edits["high"], pane.global_button)
    lefts = [_rect_in(w, win)[0] for w in row]
    assert lefts == sorted(lefts) and lefts[0] == glw_x
    assert all(w.isVisible() for w in row)


def test_the_level_controls_drive_the_pane(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.pane
    pane.level_control._buttons[1].click()  # Locked
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    pane.level_edits["high"].setText("42")
    pane.level_edits["high"].editingFinished.emit()
    assert need(win.vm.pane.levels)[1] == 42.0
    pane.global_button.click()
    lock_global_range(win.vm.pane)  # the rest of it, without the timer
    assert win.vm.pane.level_mode is LevelMode.LOCKED
    pane.level_control._buttons[0].click()
    assert win.vm.pane.level_mode is LevelMode.ADAPTIVE


def _cursor_at(win: ViewerWindow, fx, fy):
    im = win.vm.pane.image
    win.vm.pane.hover_at(need(im).x0 + fx * need(im).width, need(im).y0 + fy * need(im).height)
    QtWidgets.QApplication.processEvents()


def _mouse_at(win: ViewerWindow, fx, fy):
    """The mouse itself, at a fraction of the image: the pane also moves the readout out of its way."""
    box = win.pane.plot.vb.sceneBoundingRect()
    win.pane._on_mouse_moved(QtCore.QPointF(box.x() + fx * box.width(), box.y() + fy * box.height()))
    QtWidgets.QApplication.processEvents()


def _readout_side(win: ViewerWindow):
    """(right, bottom): the half of the image the readout is in."""
    centre = win.pane.readout.geometry().center()
    box = win.pane.glw.mapFromScene(win.pane.plot.vb.sceneBoundingRect()).boundingRect()
    return centre.x() > box.center().x(), centre.y() > box.center().y()


def test_the_readout_floats_over_the_image_and_avoids_the_cursor(win: ViewerWindow):
    pane = win.pane
    assert pane.readout.isHidden()  # nothing under the cursor yet
    _mouse_at(win, 0.5, 0.5)
    assert pane.readout.isVisible() and "Segment" in pane.readout.text() and "Value" in pane.readout.text()
    box = pane.glw.mapFromScene(pane.plot.vb.sceneBoundingRect()).boundingRect()
    geo = pane.readout.geometry()
    assert box.contains(geo.topLeft()) and box.contains(geo.bottomRight())  # inside the image
    assert _readout_side(win) == (True, False)  # top right
    _mouse_at(win, 0.95, 0.05)  # the cursor comes close: it moves left
    assert _readout_side(win) == (False, False)
    _mouse_at(win, 0.5, 0.5)  # and stays there, so that it does not jump about
    assert _readout_side(win) == (False, False)
    win.vm.pane.hover_leave()
    assert pane.readout.isHidden()


def test_the_readout_starts_top_right_again_with_a_new_data_set(win: ViewerWindow):
    _mouse_at(win, 0.95, 0.05)
    assert _readout_side(win) == (False, False)
    win.vm.load(small_demo())
    _mouse_at(win, 0.5, 0.5)
    assert _readout_side(win) == (True, False)


def test_the_readout_lets_the_mouse_through(win: ViewerWindow):
    from PySide6 import QtCore

    assert win.pane.readout.testAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)


# ---- profiles (phase 5) --------------------------------------------------------------------------
class _Click:
    """What pyqtgraph's scene hands ``sigMouseClicked`` listeners."""

    def __init__(self, scene_pos, button=None, double=False):
        from PySide6 import QtCore

        self._pos, self._double = scene_pos, double
        self._button = QtCore.Qt.MouseButton.LeftButton if button is None else button

    def scenePos(self):
        return self._pos

    def button(self):
        return self._button

    def double(self):
        return self._double


def _click_image(win: ViewerWindow, x, y, **kw):
    from PySide6 import QtCore

    scene_pos = win.pane.plot.vb.mapViewToScene(QtCore.QPointF(x, y))
    win.pane._on_mouse_clicked(
        _Click(scene_pos, **kw)  # pyrefly: ignore[bad-argument-type]  # a stand-in for pyqtgraph's event
    )
    QtWidgets.QApplication.processEvents()


def test_a_click_on_the_image_freezes_and_marks_it_and_esc_releases(win: ViewerWindow):
    from PySide6 import QtCore

    pane = win.pane
    _click_image(win, -3.0, 4.0, button=QtCore.Qt.MouseButton.RightButton)  # only the left button
    _click_image(win, -3.0, 4.0, double=True)
    assert win.vm.pane.frozen_at is None
    _click_image(win, -3.0, 4.0)
    assert win.vm.pane.frozen_at == (-3.0, 4.0)
    assert [(p.pos().x(), p.pos().y()) for p in pane.freeze_marker.points()] == [(-3.0, 4.0)]
    assert "FROZEN" in pane.tof_dock.title_label.text()
    win.rail.open("display")
    win._on_escape()  # Esc closes an open flyout first ...
    assert win.rail.open_flyout is None and win.vm.pane.frozen_at == (-3.0, 4.0)
    win._on_escape()  # ... then releases the profiles
    assert win.vm.pane.frozen_at is None and len(pane.freeze_marker.points()) == 0
    assert "CURSOR" in pane.tof_dock.title_label.text()


def test_f_freezes_and_releases_from_the_keyboard(win: ViewerWindow):
    from PySide6 import QtCore

    win.dim_controls["tof"].play_button.setFocus()
    win._on_shortcut(QtCore.Qt.Key.Key_F)
    assert win.vm.pane.frozen_at is not None
    win._on_shortcut(QtCore.Qt.Key.Key_F)
    assert win.vm.pane.frozen_at is None


def test_collapsed_tof_draws_the_profile_as_context_with_a_reference_line(win: ViewerWindow):
    pane = win.pane
    _cursor_at(win, 0.5, 0.4)
    assert pane.tof_marker_line.isVisible() and pane.tof_context.isHidden() and not pane.tof_reference_line.isVisible()
    win.tof_mode_control._buttons[1].click()  # Sum
    QtWidgets.QApplication.processEvents()
    assert not pane.tof_marker_line.isVisible() and pane.tof_reference_line.isVisible()
    assert pane.tof_context.isVisible() and "the image shows their Sum" in pane.tof_context.text()
    assert pane.tof_reference_line.value() == pytest.approx(need(win.vm.pane.tof_profile).reference)


def test_the_line_profile_plots_row_column_and_free(win: ViewerWindow):
    pane = win.pane
    _cursor_at(win, 0.5, 0.4)
    assert pane.line_curve.getData()[1] is not None and len(need(pane.line_curve.getData()[1])) == 15  # tangential bins
    assert pane.line_plot.getPlotItem().getAxis("bottom").labelText == "tangential"
    tips = [b.toolTip() for b in pane.line_mode_control._buttons]
    assert tips[:2] == ["Along tangential", "Along view"]
    assert not pane.free_roi.isVisible()
    pane.line_mode_control._buttons[2].click()  # Free
    QtWidgets.QApplication.processEvents()
    assert pane.free_roi.isVisible()
    x0, y0, x1, y1 = need(win.vm.pane.free_line)
    ends = [pane.free_roi.mapToParent(h.pos()) for h in pane.free_roi.getHandles()]
    assert [c for p in ends for c in (p.x(), p.y())] == pytest.approx([x0, y0, x1, y1])
    from PySide6 import QtCore

    pane.free_roi.movePoint(pane.free_roi.getHandles()[1], QtCore.QPointF(x1 - 2.0, y0))  # the user drags an end
    assert win.vm.pane.free_line == pytest.approx((x0, y0, x1 - 2.0, y0))
    assert pane.line_plot.getPlotItem().getAxis("bottom").labelText == "distance (bins)"
    pane.line_mode_control._buttons[0].click()
    assert not pane.free_roi.isVisible()


def _path_drawn(pane):
    if not pane.line_path.isVisible():
        return None
    xs, ys = pane.line_path.getData()
    return tuple(float(v) for v in (xs[0], ys[0], xs[1], ys[1]))


def test_the_image_shows_the_line_the_profile_reads_and_it_follows_the_cursor(win: ViewerWindow):
    pane, vm = win.pane, win.vm.pane
    assert _path_drawn(pane) is None  # no cursor yet
    _cursor_at(win, 0.5, 0.4)
    assert _path_drawn(pane) == pytest.approx(need(vm.line_profile).path)
    x0, y0, x1, y1 = need(_path_drawn(pane))
    assert y0 == y1 and (x0, x1) == pytest.approx(
        (need(vm.image).x0, need(vm.image).x0 + need(vm.image).width)
    )  # Row: across
    _cursor_at(win, 0.5, 0.7)
    assert need(_path_drawn(pane))[1] > y0  # lower down, with the cursor
    pane.line_mode_control._buttons[1].click()  # Column: from top to bottom
    QtWidgets.QApplication.processEvents()
    x0, y0, x1, y1 = need(_path_drawn(pane))
    assert x0 == x1 and (y0, y1) == pytest.approx((need(vm.image).y0, need(vm.image).y0 + need(vm.image).height))
    win.line_profile_switch.setChecked(False)  # no line profile: no line
    assert _path_drawn(pane) is None
    win.line_profile_switch.setChecked(True)
    pane.line_mode_control._buttons[2].click()  # Free: the line with its handles, not a second one
    QtWidgets.QApplication.processEvents()
    assert _path_drawn(pane) is None and pane.free_roi.isVisible()


def test_the_plot_column_keeps_its_width_whatever_it_shows(win: ViewerWindow, app: QtWidgets.QApplication):
    from pet_projection_data_visualization.view.pane import PLOT_COLUMN_WIDTH

    pane, vm = win.pane, win.vm.pane

    def widths():
        app.processEvents()
        return pane.plot_column.width(), pane.glw.width()

    before = widths()
    assert before[0] == PLOT_COLUMN_WIDTH
    _cursor_at(win, 0.1, 0.1)
    pane.overlay_switch.setChecked(True)
    pane.tof_dock.set_title("A very long title " * 10)  # long texts wrap; they do not widen the column
    pane.line_title.setText("along tangential " * 20)
    vm.set_log_display(True)
    vm.click_at(need(vm.image).x0 + 1, need(vm.image).y0 + 1)
    assert widths() == before
    for line_mode in (1, 2, 0):
        pane.line_mode_control._buttons[line_mode].click()
        assert widths() == before
    win.resize(1600, 840)  # a wider window widens the image only
    assert widths()[0] == PLOT_COLUMN_WIDTH and widths()[1] > before[1]


def test_the_per_tof_bin_overlay_adds_faint_curves(win: ViewerWindow):
    pane = win.pane
    _cursor_at(win, 0.5, 0.4)
    assert pane.overlay_curves == [] and pane.overlay_switch.isVisible()
    pane.overlay_switch.setChecked(True)
    assert len(pane.overlay_curves) == 5 and win.vm.pane.show_tof_overlay
    assert pane.overlay_curves[0].opts["pen"].color().alpha() < 255
    pane.overlay_switch.setChecked(False)
    assert pane.overlay_curves == []


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_readout_has_its_own_background_in_both_themes(win: ViewerWindow, theme):
    """A card's labels are transparent; the readout floats over the image, so it must paint the surface."""
    from PySide6 import QtGui

    from pet_projection_data_visualization.view.theme import PALETTES

    win.set_palette(PALETTES[theme])
    _cursor_at(win, 0.5, 0.5)
    image = win.pane.readout.grab().toImage()
    inside = image.pixelColor(image.width() // 2, 3)  # inside the border, above the text
    assert inside.name() == QtGui.QColor(PALETTES[theme].surface).name()


# ---- review findings ----------------------------------------------------------------------------------------
def _press_image(win: ViewerWindow, x, y):
    """A real left click on the image, press and release, through Qt's event delivery."""
    from PySide6 import QtTest

    view = win.pane.glw
    pos = view.mapFromScene(win.pane.plot.vb.mapViewToScene(QtCore.QPointF(x, y)))
    QtTest.QTest.mouseClick(
        view.viewport(), QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier, pos
    )
    QtWidgets.QApplication.processEvents()


def test_the_click_that_closes_a_flyout_does_not_freeze_or_release(win: ViewerWindow):
    vm = win.vm.pane
    win.rail.open("display")
    _press_image(win, 4.0, 6.0)
    assert win.rail.open_flyout is None and vm.frozen_at is None
    _press_image(win, 4.0, 6.0)  # the next click is an ordinary one
    assert vm.frozen_at == (4.0, 6.0)
    win.rail.open("display")
    _press_image(win, 2.0, 3.0)
    assert win.rail.open_flyout is None and vm.frozen_at == (4.0, 6.0)
    _press_image(win, 2.0, 3.0)
    assert vm.frozen_at is None


def test_a_click_elsewhere_that_closes_a_flyout_does_not_disable_the_next_image_click(win: ViewerWindow):
    from PySide6 import QtTest

    win.rail.open("display")
    QtTest.QTest.mouseClick(win.pane.metrics, QtCore.Qt.MouseButton.LeftButton)
    assert win.rail.open_flyout is None
    _press_image(win, 4.0, 6.0)
    assert win.vm.pane.frozen_at == (4.0, 6.0)


def test_the_saved_image_has_no_guides(win: ViewerWindow, tmp_path, monkeypatch):
    from PySide6 import QtGui

    pane, vm = win.pane, win.vm.pane

    def saved(name):
        out = tmp_path / name
        monkeypatch.setattr(QtWidgets.QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        win._save_image()
        QtWidgets.QApplication.processEvents()
        return QtGui.QImage(str(out))

    saved("settle.png")  # the first export settles the plot's layout: the axes get their width
    clean = saved("clean.png")
    assert not clean.isNull()
    _cursor_at(win, 0.5, 0.4)
    vm.toggle_freeze()
    assert saved("row.png") == clean
    assert pane.line_path.isVisible() and pane.freeze_marker.isVisible()  # back on screen
    pane.line_mode_control._buttons[2].click()  # Free
    assert saved("free.png") == clean and pane.free_roi.isVisible()
    with pytest.raises(OSError, match="disk full"), pane.guides_hidden():  # also after a failed export
        raise OSError("disk full")
    assert pane.free_roi.isVisible()


def test_hiding_the_line_profile_hides_the_free_line_and_showing_it_brings_it_back(win: ViewerWindow):
    pane, vm = win.pane, win.vm.pane
    vm.set_line_mode(LineMode.FREE)
    vm.set_free_line(-2.0, 1.0, 3.0, 5.0)
    win.line_profile_switch.setChecked(False)
    assert not pane.free_roi.isVisible()
    vm.step_active(1)  # still hidden in another slice
    assert not pane.free_roi.isVisible()
    win.line_profile_switch.setChecked(True)
    assert pane.free_roi.isVisible() and vm.free_line == (-2.0, 1.0, 3.0, 5.0) and vm.line_profile is not None


def test_a_level_that_could_not_be_applied_does_not_stay_in_its_box(win: ViewerWindow, monkeypatch):
    def gone(sel):
        raise OSError("drive gone")

    edit = win.pane.level_edits["high"]
    before = edit.text()
    monkeypatch.setattr(win.vm.pane._dataset, "slice", gone)
    edit.setText("777")
    edit.editingFinished.emit()
    assert "drive gone" in need(win.vm.error) and edit.text() == before


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_no_segment_is_narrower_than_its_label(win: ViewerWindow, app: QtWidgets.QApplication, theme):
    from pet_projection_data_visualization.view.theme import PALETTES

    win.set_palette(PALETTES[theme])
    for control in (win.tof_mode_control, win.mode_control, win.pane.level_control, win.pane.line_mode_control):
        for button in control._buttons:
            button.click()
            app.processEvents()
            assert all(b.width() >= b.sizeHint().width() for b in control._buttons), button.text()


def test_the_line_plot_refits_when_it_reads_another_axis(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.pane
    win.vm.pane.set_show_scanner_view(False)  # the line plot is on screen without scrolling
    _cursor_at(win, 0.5, 0.4)
    app.processEvents()
    view = pane.line_plot.getPlotItem().vb
    view.setXRange(-1, 1, padding=0)  # the user zooms in ...
    _cursor_at(win, 0.5, 0.6)
    app.processEvents()
    assert view.viewRange()[0] == pytest.approx([-1, 1])  # ... and keeps the zoom along the same axis
    pane.line_mode_control._buttons[1].click()  # Column: another axis
    app.processEvents()
    lo, hi = view.viewRange()[0]
    xs = need(win.vm.pane.line_profile).x
    assert lo <= xs[0] and hi >= xs[-1]


def _tof_source(counts):
    """One LOR's TOF bins ``counts`` everywhere, as a one-segment data set."""
    import numpy as np

    from pet_projection_data_visualization.sources import ArraySource

    data = np.tile(np.asarray(counts, dtype=np.float32)[:, None, None, None], (1, 6, 4, 7))
    return ArraySource({0: data}, name="tof")


def test_the_reference_line_does_not_flatten_the_profile(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.pane
    view = pane.tof_plot.getPlotItem().vb
    for counts, fits in (([5.0] * 60, False), ([1.0, 5.0, 1.0], True), ([5.0] * 60, False)):
        assert win.vm.load(_tof_source(counts))
        win.tof_mode_control._buttons[1].click()  # Sum
        _cursor_at(win, 0.5, 0.5)
        app.processEvents()
        assert need(win.vm.pane.tof_profile).reference == sum(counts) == pane.tof_reference_line.value()
        assert (view.viewRange()[1][1] >= sum(counts)) is fits and view.viewRange()[1][1] < 10


def test_the_tof_plot_can_be_panned_below_zero_only_for_negative_counts(win: ViewerWindow):
    for counts, floor in (([1.0, 2.0], 0.0), ([-1.0, 2.0], None), ([1.0, 2.0], 0.0)):
        assert win.vm.load(_tof_source(counts))
        _cursor_at(win, 0.5, 0.5)
        assert win.pane.tof_view.state["limits"]["yLimits"][0] == floor


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_a_profile_with_a_bad_bin_has_no_reference_line(win: ViewerWindow, app: QtWidgets.QApplication, bad):
    assert win.vm.load(_tof_source([1.0, bad, 2.0]))
    win.tof_mode_control._buttons[1].click()  # Sum: NaN or inf, which pyqtgraph cannot draw
    _cursor_at(win, 0.5, 0.5)
    app.processEvents()
    assert not win.pane.tof_reference_line.isVisible()
    win.pane.tof_plot.grab()


@pytest.mark.parametrize("height", [600, 840])
@pytest.mark.parametrize("width", [1100, 1320])  # popped out, docked
def test_the_captions_never_cut_off_a_plot(win: ViewerWindow, app: QtWidgets.QApplication, width, height):
    win.resize(width, height)
    app.processEvents()
    win.pane.plot_panel.set_open(True)
    assert win.pane.plot_panel.popped_out is (width == 1100)
    win.tof_mode_control._buttons[1].click()
    _cursor_at(win, 0.5, 0.5)
    win.vm.pane.toggle_freeze()
    win.vm.pane.step_active(1)  # the longest captions
    for _ in range(5):
        app.processEvents()
    for card, plot in ((win.pane.tof_dock, win.pane.tof_plot), (win.pane.line_dock, win.pane.line_plot)):
        assert plot.geometry().bottom() <= card.contentsRect().bottom()


# ---- the 3D scanner view (#54) ------------------------------------------------------------------------
def _press(app, widget, key):
    for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
        app.sendEvent(widget, QtGui.QKeyEvent(kind, key, QtCore.Qt.KeyboardModifier.NoModifier))


def test_scanner_card_is_first_and_can_be_hidden(win, app):
    pane = win.pane
    assert pane.plot_splitter.widget(0) is pane.scanner_dock and pane.scanner_view.isVisible()
    assert win.scanner_view_switch.isChecked()
    win.scanner_view_switch.setChecked(False)
    assert pane.scanner_dock.isHidden() and pane.plot_column.isVisible()
    win.tof_profile_switch.setChecked(False)
    win.line_profile_switch.setChecked(False)
    assert pane.plot_column.isHidden()
    win.scanner_view_switch.setChecked(True)
    app.processEvents()
    assert pane.plot_column.isVisible() and pane.scanner_view.isVisible()


def test_demo_card_says_the_scanner_is_invented_and_a_note_replaces_the_view(win, app):
    dock = win.pane.scanner_dock
    assert dock.title_label.text() == "SCANNER VIEW (INVENTED SCANNER)" and win.pane.scanner_note.isHidden()
    win.vm.load(non_tof_source())
    app.processEvents()
    assert dock.title_label.text() == "SCANNER VIEW"
    assert win.pane.scanner_view.isHidden() and win.pane.scanner_note.text() == formatting.describe_geometry_note(
        GeometryNote.MISSING
    )
    assert dock.height() < 120  # the plots get the room
    win.vm.load(small_demo())
    app.processEvents()
    assert win.pane.scanner_view.isVisible() and win.pane.scanner_view.height() >= MIN_HEIGHT


def test_arrow_keys_rotate_the_focused_view_and_do_not_step_the_slice(win, app):
    view, sel, camera = win.pane.scanner_view, win.vm.pane._selection, win.pane.scanner_view.camera
    view.setFocus()
    assert win.focusWidget() is view
    win._on_shortcut(QtCore.Qt.Key.Key_Right)  # what the window's shortcut runs
    win._run_waiting_steps()
    assert view.camera != camera and win.vm.pane._selection == sel
    win.pages.setFocus()
    camera = view.camera
    win._on_shortcut(QtCore.Qt.Key.Key_Right)
    win._run_waiting_steps()
    assert view.camera == camera and win.vm.pane._selection.axial == sel.axial + 1


def test_using_the_view_changes_no_selection(win, app):
    view, sel = win.pane.scanner_view, win.vm.pane._selection
    view.setFocus()
    for key in (QtCore.Qt.Key.Key_Up, QtCore.Qt.Key.Key_Plus, QtCore.Qt.Key.Key_Home, QtCore.Qt.Key.Key_Left):
        _press(app, view, key)
    assert win.vm.pane._selection == sel and win.vm.pane.frozen_at is None


@pytest.mark.parametrize("focus", ["view", "preset"])
@pytest.mark.parametrize("how", ["load", "hide"])
def test_a_vanishing_scanner_view_gives_the_keys_back_to_the_slice(win, app, focus, how):
    win.activateWindow()
    app.processEvents()
    widget = win.pane.scanner_view if focus == "view" else win.pane.preset_buttons["Side"]
    widget.setFocus()
    assert QtWidgets.QApplication.focusWidget() is widget
    if how == "load":
        win.vm.load(non_tof_source())
    else:
        win.vm.pane.set_show_scanner_view(False)
    app.processEvents()
    assert win.focusWidget() is win.pages
    axial, mode = win.vm.pane._selection.axial, win.vm.pane.line_mode
    win._on_shortcut(QtCore.Qt.Key.Key_Right)
    win._run_waiting_steps()
    assert win.vm.pane._selection.axial == axial + 1 and win.vm.pane.line_mode is mode


def test_face_view_is_offered_only_with_a_view_to_face(win, app):
    vm, button = win.vm.pane, win.pane.preset_buttons["Seen from the face"]
    assert not button.isEnabled()  # a sinogram shows every view
    vm.click_at(2, 4)
    assert button.isEnabled()
    vm.release_freeze()
    assert not button.isEnabled()
    vm.set_slice_mode(ImageType.VIEWGRAM)
    assert button.isEnabled()
    win.activateWindow()
    app.processEvents()
    button.setFocus()
    vm.set_slice_mode(ImageType.SINOGRAM)
    assert not button.isEnabled() and win.focusWidget() is win.pages


@pytest.mark.parametrize("size", [(1320, 840), (1270, 690), (1320, 600)])  # the column scrolls in the lower ones
def test_the_handles_between_the_cards_work(win, app, size):
    win.resize(*size)
    for _ in range(5):
        app.processEvents()
    splitter = win.pane.plot_splitter
    before = splitter.sizes()
    splitter.moveSplitter(splitter.handle(2).y() - 30, 2)
    assert splitter.sizes()[2] >= before[2] + 25


def test_the_camera_stays_when_the_slice_changes(win):
    view = win.pane.scanner_view
    view.set_camera(view.camera.rotated(30, 10))
    camera = view.camera
    win.vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    win.vm.pane.step("view", 2)
    assert view.camera == camera


def test_the_scanner_view_shows_the_viewgram_in_the_images_colours(win):
    vm, view = win.vm.pane, win.pane.scanner_view
    assert view._image is None  # a sinogram is not drawn in 3D
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.set_colormap("grey")
    vm.set_manual_levels(1e6, 2e6)  # everything is below the levels: black
    shown = need(view._image)
    assert shown.shape[:2] == need(vm.image).data.shape and not shown[..., :3].any()
    vm.set_manual_levels(-2e6, -1e6)
    assert (need(view._image) == 255).all()
    vm.set_colormap("viridis")
    assert not (need(view._image) == 255).all()  # only the colours changed
    before = need(view._image)
    win.pane.hist.gradient.loadPreset("thermal")  # chosen on the colour bar itself
    assert not np.array_equal(need(view._image), before)
    before = need(view._image)
    vm.set_show_scanner_view(False)
    vm.step("view", 1)
    vm.set_show_scanner_view(True)
    assert view._image is not None and view._image is not before
    vm.set_slice_mode(ImageType.TANGENTIAL)
    assert view._image is None


@pytest.mark.parametrize("change", ["hsv", "cyclic"])
def test_colours_that_are_no_colour_map_reach_the_scanner_view_and_do_not_stop_the_slices(win, app, change):
    """The viewer hides the colour bar's own menu, which offers these. pyqtgraph makes no ``ColorMap`` of HSV."""
    vm, view, gradient = win.vm.pane, win.pane.scanner_view, win.pane.hist.gradient
    vm.set_slice_mode(ImageType.VIEWGRAM)
    before = need(view._image)
    if change == "hsv":
        gradient.hsvAction.trigger()
    else:
        gradient.loadPreset(change)
        assert not np.array_equal(need(view._image), before)
    vm.step("view", 1)
    app.processEvents()
    np.testing.assert_array_equal(win.pane.img.image, need(vm.image).data)


def test_the_scanner_view_has_exactly_the_images_colours(win, app):
    vm = win.vm.pane
    vm.set_slice_mode(ImageType.VIEWGRAM)
    app.processEvents()
    win.pane.img.render()
    drawn = win.pane.img.qimage.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
    rows, columns = need(vm.image).data.shape
    pixels = np.frombuffer(drawn.constBits(), np.uint8).reshape(rows, drawn.bytesPerLine())[:, : 4 * columns]
    difference = pixels.reshape(rows, columns, 4).astype(int) - need(win.pane.scanner_view._image)
    assert np.abs(difference).max() <= 1


def test_theme_reaches_the_scanner_view(win):
    win.set_palette(LIGHT)
    assert win.pane.scanner_view._palette is LIGHT


def test_presets_turn_the_camera_and_keep_the_zoom(win):
    view, buttons = win.pane.scanner_view, win.pane.preset_buttons
    view.set_camera(view.camera.zoomed(2))
    buttons["Along the axis"].click()
    assert view.camera == Camera(0, 0, 2)
    buttons["Side"].click()
    assert view.camera == Camera(-90, 0, 2)


def test_face_view_looks_along_the_lors_once(win):
    vm, view = win.vm.pane, win.pane.scanner_view
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.set_value("view", 2)
    win.pane.preset_buttons["Seen from the face"].click()
    camera = view.camera
    assert abs(camera.eye_direction() @ vm.scanner_scene.panel.normal) > 0.999
    vm.set_value("view", 7)
    assert view.camera == camera


def test_preset_labels_are_not_cut_off_in_the_light_theme(win, app):
    win.set_palette(LIGHT)
    app.processEvents()
    for button in win.pane.preset_buttons.values():
        option = QtWidgets.QStyleOptionButton()
        button.initStyleOption(option)
        room = button.style().subElementRect(QtWidgets.QStyle.SubElement.SE_PushButtonContents, option, button)
        assert room.width() >= button.fontMetrics().horizontalAdvance(button.text()), button.text()


def test_presets_are_reachable_with_tab_and_hidden_with_the_note(win, app):
    for button in win.pane.preset_buttons.values():
        assert button.focusPolicy() & QtCore.Qt.FocusPolicy.TabFocus and button.toolTip()
    assert not win.pane.scanner_presets.isHidden()
    win.vm.load(non_tof_source())
    assert win.pane.scanner_presets.isHidden()


def test_the_line_plot_says_when_the_frozen_lor_is_not_on_the_image(win: ViewerWindow, app: QtWidgets.QApplication):
    pane = win.vm.pane
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_value("segment", 0)
    _cursor_at(win, 0.5, 0.97)
    pane.toggle_freeze()
    pane.set_value("segment", 1)  # fewer axial positions
    assert pane.line_profile is None and "Esc releases it" in win.pane.line_title.text()
    pane.hover_leave()
    pane.release_freeze()
    assert win.pane.line_title.text().startswith("hover over the image")


def test_new_data_of_the_same_size_is_not_drawn_with_the_old_zoom(win: ViewerWindow, app: QtWidgets.QApplication):
    view = win.pane.line_plot.getPlotItem().vb
    for scale in (1.0, 1000.0):
        assert win.vm.load(_tof_source([scale, 2 * scale]))
        _cursor_at(win, 0.5, 0.5)
        app.processEvents()
        peak = max(need(win.vm.pane.line_profile).y)
        assert view.viewRange()[1][0] <= peak <= view.viewRange()[1][1]
        view.setYRange(0, scale / 100)  # the user zooms in


# ---- the mouse over the image ----
def _on_screen(pane, x, y):
    """The widget position of a point in axis coordinates."""
    from PySide6 import QtCore

    return pane.glw.mapFromScene(pane.plot.vb.mapViewToScene(QtCore.QPointF(x, y)))


def _drag(pane, start, stop, modifier):
    """Drag over the image. pyqtgraph starts a drag only after the mouse has moved some way."""
    from PySide6 import QtCore, QtTest

    qt, port = QtTest.QTest, pane.glw.viewport()
    left = QtCore.Qt.MouseButton.LeftButton
    qt.mouseMove(port, start)
    qt.mousePress(port, left, modifier, start)
    for i in range(1, 11):
        pos = start + (stop - start) * i / 10
        event = QtGui.QMouseEvent(
            QtCore.QEvent.Type.MouseMove,
            QtCore.QPointF(pos),
            port.mapToGlobal(QtCore.QPointF(pos)),
            QtCore.Qt.MouseButton.NoButton,
            left,
            modifier,
        )
        QtWidgets.QApplication.sendEvent(port, event)
        qt.qWait(15)  # pyqtgraph drops moves that follow too soon
    qt.mouseRelease(port, left, modifier, stop)
    QtWidgets.QApplication.processEvents()


def test_leaving_the_image_widget_ends_the_hover(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtCore

    _cursor_at(win, 0.5, 0.5)
    assert win.pane.readout.isVisible()
    app.sendEvent(win.pane.glw, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    assert not win.pane.readout.isVisible() and win.vm.pane.readout == ()


def _rest_mouse(win: ViewerWindow, fx: float, fy: float) -> QtCore.QPoint:
    """Move the mouse to a fraction of the image, with real events, and return its place in the image area."""
    box = win.pane.plot.vb.sceneBoundingRect()
    at = win.pane.glw.mapFromScene(QtCore.QPointF(box.x() + fx * box.width(), box.y() + fy * box.height()))
    QtTest.QTest.mouseMove(win.pane.glw.viewport(), at)
    return at


def _readout_at(win: ViewerWindow, at: QtCore.QPoint):
    """What the readout must say for the mouse at ``at``."""
    p, vm = win.pane.plot.vb.mapSceneToView(win.pane.glw.mapToScene(at)), win.vm.pane
    shown = vm.readout
    vm.hover_at(p.x(), p.y())
    expected, vm.readout = vm.readout, shown
    return expected


def test_the_readout_follows_a_resize_under_a_resting_mouse(win: ViewerWindow):
    at = _rest_mouse(win, 0.8, 0.5)
    QtTest.QTest.qWait(50)
    before = win.vm.pane.readout
    assert before and before == _readout_at(win, at)
    win.resize(win.width() - 100, win.height())
    # With a wide font the statistics then take a second row, which resizes the image once more. Not a loop that asks
    # _readout_at until it agrees: that moves the view model's own cursor, and the late resize would then change nothing.
    QtTest.QTest.qWait(300)
    assert win.vm.pane.readout == _readout_at(win, at) != before


def test_the_readout_follows_longer_numbers_on_the_colour_bar(win: ViewerWindow):
    """They make the picture narrower under a resting mouse (#438)."""
    vm, vb = win.vm.pane, win.pane.plot.vb
    vm.set_manual_levels(0.0, 5.0)
    QtTest.QTest.qWait(50)
    im = need(vm.image)
    # just left of the edge between the last two bins: a narrower picture puts the next bin there
    at = _rest_mouse(win, 1 - 1 / im.width - 2 / vb.sceneBoundingRect().width(), 0.5)
    QtTest.QTest.qWait(50)
    before = vm.readout
    vm.set_manual_levels(0.0, 123456789.0)
    QtTest.QTest.qWait(300)  # a slow computer takes longer to lay the picture out again
    assert vm.readout == _readout_at(win, at) != before


def test_the_last_movement_of_the_mouse_is_read(win: ViewerWindow, monkeypatch: pytest.MonkeyPatch):
    """pyqtgraph drops a move that comes soon after the one before (#439)."""
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", 1)  # one move a second
    monkeypatch.setattr(win.pane.plot.scene(), "_lastMoveEventTime", 0)
    first = _rest_mouse(win, 0.3, 0.3)
    assert win.vm.pane.readout == _readout_at(win, first)  # at once
    last = _rest_mouse(win, 0.6, 0.6)
    for _ in range(100):  # a busy computer runs the timer late
        if win.vm.pane.readout == _readout_at(win, last):
            break
        QtTest.QTest.qWait(20)
    assert win.vm.pane.readout == _readout_at(win, last) != _readout_at(win, first)


def test_a_mouse_that_left_is_not_read_again(
    win: ViewerWindow, app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setitem(pg.CONFIG_OPTIONS, "mouseRateLimit", 1)
    for fx in (0.3, 0.6):  # the second move is dropped, and would be read later
        _rest_mouse(win, fx, 0.5)
    app.sendEvent(win.pane.glw, QtCore.QEvent(QtCore.QEvent.Type.Leave))
    win.resize(1200, 800)
    QtTest.QTest.qWait(50)
    assert win.vm.pane.readout == ()


@pytest.mark.parametrize("size", [(1064, 700), (1320, 840)])
def test_the_readout_never_covers_the_cursor(win: ViewerWindow, app: QtWidgets.QApplication, size):
    win.resize(*size)
    for _ in range(5):
        app.processEvents()
    pane = win.pane
    box = pane.plot.vb.sceneBoundingRect()
    for i in range(1, 20):
        for j in range(1, 20):
            pos = QtCore.QPointF(box.x() + i / 20 * box.width(), box.y() + j / 20 * box.height())
            pane._on_mouse_moved(pos)
            assert pane.readout.isVisible() and not pane.readout.geometry().contains(pane.glw.mapFromScene(pos))


def test_a_click_on_the_free_line_does_not_freeze_the_profiles(win: ViewerWindow, app: QtWidgets.QApplication):
    from PySide6 import QtCore, QtTest

    vm, pane = win.vm.pane, win.pane
    vm.set_line_mode(LineMode.FREE)
    app.processEvents()
    x0, y0, x1, y1 = need(vm.free_line)
    left = QtCore.Qt.MouseButton.LeftButton
    for x, y in ((x0, y0), ((x0 + x1) / 2, (y0 + y1) / 2)):  # a handle, the line
        QtTest.QTest.mouseClick(pane.glw.viewport(), left, pos=_on_screen(pane, x, y))
        assert vm.frozen_at is None
        app.processEvents()
        QtTest.QTest.qWait(app.doubleClickInterval() + 20)  # or the next click is a double click
    QtTest.QTest.mouseClick(pane.glw.viewport(), left, pos=_on_screen(pane, x1, y0))
    assert vm.frozen_at is not None


@pytest.mark.parametrize("modifier", ["NoModifier", "ShiftModifier", "AltModifier"])
def test_dragging_the_free_line_keeps_it_where_the_profile_reads(
    win: ViewerWindow, app: QtWidgets.QApplication, modifier
):
    """Shift scaled and Alt rotated the line item, which then drew every later line in the wrong place."""
    from PySide6 import QtCore

    vm, pane = win.vm.pane, win.pane
    vm.set_line_mode(LineMode.FREE)
    app.processEvents()
    before = vm.free_line
    x0, y0, x1, y1 = need(before)
    middle = _on_screen(pane, (x0 + x1) / 2, (y0 + y1) / 2)
    _drag(pane, middle, middle + QtCore.QPoint(0, -30), QtCore.Qt.KeyboardModifier[modifier])
    if modifier == "NoModifier":
        assert vm.free_line != before
    after = need(vm.free_line)
    # never a new shape. Alt reaches pyqtgraph on Linux, not on Windows, where this is a plain drag
    assert (after[2] - after[0], after[3] - after[1]) == pytest.approx((x1 - x0, y1 - y0))
    vm.set_line_mode(LineMode.ROW)
    vm.set_line_mode(LineMode.FREE)
    app.processEvents()
    ends = [pane.free_roi.mapToParent(h.pos()) for h in pane.free_roi.getHandles()]
    assert [c for p in ends for c in (p.x(), p.y())] == pytest.approx(vm.free_line)


def test_the_slice_title_is_only_on_the_saved_picture(win: ViewerWindow, app: QtWidgets.QApplication):
    """On the screen the chips say it. A title too long for the picture is shortened, and never widens the window."""
    pane, plot = win.pane, win.pane.plot
    win.resize(1320, 840)
    app.processEvents()
    size, room = win.size(), plot.vb.size()
    assert not plot.titleLabel.isVisible()
    with pane.guides_hidden():
        assert plot.titleLabel.isVisible() and plot.titleLabel.text == need(pane.vm.image).title
        assert plot.vb.size().height() < room.height()  # above the image, not over it
    assert not plot.titleLabel.isVisible() and plot.vb.size() == room
    win.resize(100, 700)  # as narrow as it gets
    for _ in range(5):
        app.processEvents()
    size = win.size()
    win.vm.pane.set_slice_mode(ImageType.TANGENTIAL)
    win.vm.pane.set_tof_mode(TofDisplay.MEAN)
    app.processEvents()
    least = pane.minimumSizeHint()
    for length in range(40, 160, 3):
        show_title(plot, ("Tangential position segment 0, " * 6)[:length])
        assert plot.titleLabel.item.sceneBoundingRect().right() <= plot.sceneBoundingRect().right(), length
    assert plot.titleLabel.text.endswith("\u2026") and win.width() <= size.width() + 8
    assert plot.titleLabel.item.sceneBoundingRect().right() <= plot.sceneBoundingRect().right()
    hide_title(plot)
    app.processEvents()
    assert pane.minimumSizeHint() == least  # the title leaves no width behind


def test_the_scanner_view_follows_a_level_while_it_is_dragged(win, app):
    vm = win.vm.pane
    vm.set_slice_mode(ImageType.VIEWGRAM)
    app.processEvents()
    before, levels = need(win.pane.scanner_view._image), need(vm.levels)
    win.pane.hist.region.lines[1].setValue(levels[1] / 4)  # moved, not yet let go
    assert vm.levels == levels
    dragged = need(win.pane.scanner_view._image)
    assert not np.array_equal(dragged, before)
    win.pane.hist.region.lines[1].setValue(levels[0])  # both levels the same: there is nothing to colour by
    np.testing.assert_array_equal(need(win.pane.scanner_view._image), dragged)


@pytest.mark.parametrize("way", ["narrowed", "escape"])
def test_a_plot_column_that_is_put_away_leaves_the_keys_to_the_slice(win, app, way):
    vm, panel = win.vm.pane, win.pane.plot_panel
    win.resize(1320 if way == "narrowed" else 800, 840)
    app.processEvents()
    if way == "escape":
        QtTest.QTest.mouseClick(panel.tab, QtCore.Qt.MouseButton.LeftButton)
        app.processEvents()
    QtTest.QTest.mouseClick(win.pane.scanner_view, QtCore.Qt.MouseButton.LeftButton)
    assert win.focusWidget() is win.pane.scanner_view
    if way == "escape":
        QtTest.QTest.keyClick(win.focusWidget(), QtCore.Qt.Key.Key_Escape)
    else:
        win.resize(800, 700)
    app.processEvents()
    assert panel.folded and not panel.popped_out
    assert win.focusWidget() is win.pages
    mode, axial = vm.slice_mode, need(vm._selection).axial
    QtTest.QTest.keyClick(need(win.focusWidget()), QtCore.Qt.Key.Key_Right)
    win._run_waiting_steps()
    assert (vm.slice_mode, need(vm._selection).axial) == (mode, axial + 1)


@pytest.mark.parametrize("theme", [DARK, LIGHT], ids=["dark", "light"])
def test_the_lines_on_the_image_show_on_every_part_of_every_colour_map(app: QtWidgets.QApplication, theme: Palette):
    """#321: each line has a halo of the opposite brightness; where one fades into the image, the other shows."""
    for name in COLORMAP_OPTIONS.values:
        table = colormap(name).getLookupTable(nPts=256)[:, :3]
        for line in (theme.marker, theme.ring):
            for red, green, blue in table:
                under = f"#{red:02x}{green:02x}{blue:02x}"
                assert max(contrast_ratio(line, under), contrast_ratio(theme.halo, under)) > 2


@pytest.mark.parametrize("theme", [DARK, LIGHT], ids=["dark", "light"])
@pytest.mark.parametrize("guide", ["row", "mark", "free", "hovered"])
def test_the_lines_on_the_image_have_a_halo(win: ViewerWindow, theme: Palette, guide: str):
    pane = win.pane
    win.set_palette(theme)
    pane.vm.click_at(2.0, 4.0)
    pane.line_mode_control._buttons[2 if guide in ("free", "hovered") else 0].click()
    items = {"row": pane.line_path, "mark": pane.freeze_marker, "free": pane.free_roi, "hovered": pane.free_roi}
    for item in items.values():
        item.setVisible(item is items[guide])
    pane.free_roi.setMouseHover(guide == "hovered")
    pane.img.setVisible(False)
    background = "#808080"  # far from the colours of the lines and of their halos
    pane.glw.setBackground(background)
    QtWidgets.QApplication.processEvents()
    picture = pane.glw.grab().toImage()
    area = pane.plot.vb.sceneBoundingRect().toRect()
    seen = {
        picture.pixelColor(x, y).name()
        for x in range(area.left(), area.right())
        for y in range(area.top(), area.bottom())
    }

    def distance(a: str, b: str) -> int:
        return sum(abs(x - y) for x, y in zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]), strict=True))

    # where a line lies between two rows of pixels, it may fill none of them completely
    assert min(distance(theme.halo, colour) for colour in seen) < 0.3 * distance(theme.halo, background)
    line = theme.ring if guide == "free" else theme.marker
    assert min(distance(line, colour) for colour in seen) <= 0.3 * distance(line, theme.halo)
