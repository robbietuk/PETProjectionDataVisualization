# SPDX-License-Identifier: Apache-2.0
"""The viewer opened from another program: that program's look and its pyqtgraph defaults stay as they are (#295, #296),
and each viewer has its own theme. Real PySide6 and pyqtgraph, offscreen."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from fakes import small_demo
from helpers import as_is, need, without_garbage_collection
from pet_projection_data_visualization import app as app_module
from pet_projection_data_visualization.view.theme import DARK, LIGHT, PALETTES
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel

CALLERS_SHEET = "QLabel { color: #123456; }"


@pytest.fixture
def app():
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert isinstance(application, QtWidgets.QApplication)
    return application


@pytest.fixture
def callers_app(app: QtWidgets.QApplication):
    """The application of a program with a look of its own."""
    old = app.style().name(), app.palette(), app.styleSheet()
    with without_garbage_collection():
        app.setStyle("Windows")
        app.setPalette(QtGui.QPalette(QtGui.QColor("#aabbcc")))
        app.setStyleSheet(CALLERS_SHEET)
    yield app
    with without_garbage_collection():
        app.setStyleSheet(old[2])
        app.setPalette(old[1])
        app.setStyle(old[0])


@pytest.fixture
def open_viewer(app: QtWidgets.QApplication):
    windows: list[ViewerWindow] = []

    def open_one(theme=DARK) -> ViewerWindow:
        window = ViewerWindow(ViewerViewModel(as_is), theme)
        window.vm.load(small_demo())
        window.show()
        app.processEvents()
        windows.append(window)
        return window

    yield open_one
    for window in windows:
        window.close()
        window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _look(app: QtWidgets.QApplication) -> tuple[object, ...]:
    return app.style().name(), app.styleSheet(), app.palette().window().color().name(), app.font().toString()


@pytest.mark.parametrize("theme", sorted(PALETTES))
def test_launch_leaves_the_look_of_the_callers_program(callers_app: QtWidgets.QApplication, theme: str):
    callers_window = QtWidgets.QWidget()
    label = QtWidgets.QLabel("a label of the caller", callers_window)
    callers_window.show()
    callers_app.processEvents()
    before, picture = _look(callers_app), callers_window.grab().toImage()
    while_open: list[tuple[object, ...]] = []
    pictures: list[QtGui.QImage] = []

    def look_and_close() -> None:
        while_open.append(_look(callers_app))
        pictures.append(callers_window.grab().toImage())
        for window in callers_app.topLevelWidgets():
            if isinstance(window, ViewerWindow) and window.isVisible():
                window.set_palette(LIGHT if theme == DARK.name else DARK)
                while_open.append(_look(callers_app))
                window.close()

    QtCore.QTimer.singleShot(50, look_and_close)
    assert app_module.launch(small_demo(), theme=theme) == 0
    assert while_open == [before, before]
    assert _look(callers_app) == before
    assert pictures == [picture]
    assert callers_window.grab().toImage() == picture
    assert label.palette().windowText().color().name() == "#123456"
    callers_window.close()


def test_the_viewer_looks_the_same_in_a_program_with_another_look(app: QtWidgets.QApplication, open_viewer):
    """Qt passes a stylesheet, but not the palette, on to the widgets in a window: what is drawn from the palette
    (shadows, scroll bars, the tab of the folded plots) must not take the caller's colours."""

    def picture() -> QtGui.QImage:
        window = open_viewer()
        window.resize(960, 840)  # narrow enough for the tab
        window.rail.open("info")  # with a horizontal scroll bar
        for _ in range(5):
            app.processEvents()
        return window.grab().toImage()

    alone = picture()
    old = app.palette(), app.style().name()
    try:
        with without_garbage_collection():
            app.setStyle("Windows")
            app.setPalette(QtGui.QPalette(QtGui.QColor("#ff0000")))
        assert picture() == alone
    finally:
        with without_garbage_collection():
            app.setStyle(old[1])
            app.setPalette(old[0])


@pytest.mark.parametrize("theme", [DARK, LIGHT])
def test_the_colour_map_list_has_no_colours_of_the_caller(app: QtWidgets.QApplication, open_viewer, theme):
    old = app.palette()
    with without_garbage_collection():
        app.setPalette(QtGui.QPalette(QtGui.QColor("#ff0000")))
    try:
        window = open_viewer(theme)
        window.rail.open("display")
        combo = need(window.findChild(QtWidgets.QComboBox))
        combo.showPopup()
        app.processEvents()
        picture = combo.view().window().grab().toImage()
        combo.hidePopup()
    finally:
        with without_garbage_collection():
            app.setPalette(old)
    beside_the_list = QtGui.QColor(picture.pixelColor(picture.width() // 2, 2))
    assert beside_the_list.hsvSaturation() < 60  # not red
    assert abs(beside_the_list.lightness() - QtGui.QColor(theme.surface).lightness()) < 30


ITEMS = "QMenuBar::item, QMenu::item, QComboBox::item, QListView::item"
SELECTED = ", ".join(f"{item}:selected" for item in ITEMS.split(", "))


@pytest.mark.parametrize(
    "sheet",
    [
        "QWidget { background: white; color: black; }",
        "* { background: #102030; }",
        f"{ITEMS}, {SELECTED} {{ background-color: white; color: white; selection-color: white; }}",
    ],
)
@pytest.mark.parametrize("theme", [DARK, LIGHT])
def test_a_stylesheet_of_the_caller_does_not_hide_the_viewers_texts(
    app: QtWidgets.QApplication, open_viewer, sheet: str, theme
):
    def pictures() -> dict[str, QtGui.QImage]:
        window = open_viewer(theme)
        window.rail.open("display")
        menu = window.menu_bar.findChildren(QtWidgets.QMenu)[0]  # QAction.menu() loses it in PySide6 before 6.11.3
        menu.popup(QtCore.QPoint(0, 0))
        menu.setActiveAction(menu.actions()[0])
        app.processEvents()
        shown = {"menu": menu.grab().toImage()}
        menu.close()
        combo = need(window.findChild(QtWidgets.QComboBox))
        combo.showPopup()
        app.processEvents()
        shown["list"] = combo.view().window().grab().toImage()
        combo.hidePopup()
        window.rail.open("info")
        for _ in range(5):
            app.processEvents()
        return shown | {"window": window.grab().toImage()}

    alone, old = pictures(), app.styleSheet()
    with without_garbage_collection():
        app.setStyleSheet(sheet)
    try:
        among = pictures()
    finally:
        with without_garbage_collection():
            app.setStyleSheet(old)
    assert [name for name in alone if among[name] != alone[name]] == []


def test_two_viewers_can_have_different_themes(open_viewer):
    dark, light = open_viewer(DARK), open_viewer(LIGHT)

    def corners() -> list[str]:
        return [w.grab().toImage().pixelColor(2, w.height() // 2).name() for w in (dark, light)]

    assert corners() == [DARK.canvas, LIGHT.canvas]
    dark.set_palette(LIGHT)
    assert corners() == [LIGHT.canvas, LIGHT.canvas]
    dark.set_palette(DARK)
    assert corners() == [DARK.canvas, LIGHT.canvas]


@pytest.mark.parametrize("theme", [DARK, LIGHT])
def test_the_file_window_is_readable_whatever_the_callers_colours(app: QtWidgets.QApplication, open_viewer, theme):
    """Qt's own file window, on a Linux desktop without one, gets the viewer's stylesheet but the caller's palette."""
    dialog = QtWidgets.QFileDialog(open_viewer(theme))
    dialog.setOption(QtWidgets.QFileDialog.Option.DontUseNativeDialog)
    dialog.show()
    app.processEvents()
    views = [v for v in dialog.findChildren(QtWidgets.QAbstractItemView) if v.isVisible()]
    assert views
    for view in views:
        picture = view.viewport().grab().toImage()
        assert picture.pixelColor(picture.width() - 3, picture.height() - 3).name() == theme.raised
    dialog.close()


def test_the_viewer_leaves_pyqtgraphs_defaults_and_does_not_need_them(open_viewer):
    names = ("imageAxisOrder", "antialias")
    assert [pg.getConfigOption(name) for name in names] == ["col-major", False]
    pane = open_viewer().pane
    assert [pg.getConfigOption(name) for name in names] == ["col-major", False]
    assert pane.img.axisOrder == "row-major"
    rows, columns = pane.img.image.shape
    assert (pane.img.width(), pane.img.height()) == (columns, rows) and rows != columns
    pane.vm.set_show_tof_overlay(True)
    pane.vm.hover_at(0.0, 3.0)
    assert pane.overlay_curves
    curves = [pane.tof_curve, pane.line_curve, pane.line_path, pane.freeze_marker, *pane.overlay_curves]
    assert all(item.opts["antialias"] for item in (*curves, *pane.hist.plots))
