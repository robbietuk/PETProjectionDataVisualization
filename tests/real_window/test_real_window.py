# SPDX-License-Identifier: Apache-2.0
"""The viewer in a real X11 window, used with a real mouse and keyboard. Run it with ``scripts/ci_real_window.sh``.

The other view tests use Qt's offscreen platform and events made inside Qt. Here the window goes through Qt's
``xcb`` plugin, an X server and a window manager; xdotool sends the input to the X server, as a mouse and a
keyboard would; and what is checked for looks is a picture of the screen, not of the widget.

The tests find each control through the window's attributes and never use fixed positions, sizes or colours, so
a change of layout or theme does not break them. ``PET_PDV_SCREENSHOTS=<folder>`` keeps the pictures.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from helpers import need

# Only the script sets PET_PDV_REAL_WINDOW: on your own desktop, these tests would take over your mouse and keyboard
if os.environ.get("PET_PDV_REAL_WINDOW") != "1" or os.environ.get("QT_QPA_PLATFORM") != "xcb":
    pytest.skip("needs a real X11 window: run scripts/ci_real_window.sh", allow_module_level=True)

from PySide6 import QtCore, QtGui, QtWidgets

from pet_projection_data_visualization.app import build
from pet_projection_data_visualization.model import SliceMode
from pet_projection_data_visualization.view.styling import apply_theme
from pet_projection_data_visualization.view.theme import PALETTES
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import LevelMode

TIMEOUT_S = 10.0


def wait_for(condition: Callable[[], bool], what: str) -> None:
    """Run the event loop until ``condition()``; fail the test, saying ``what`` was missing, if it never is."""
    __tracebackhide__ = True
    deadline = time.monotonic() + TIMEOUT_S
    while not condition():
        assert time.monotonic() < deadline, f"after {TIMEOUT_S:g} s: {what}"
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)


def settle(seconds: float = 0.3) -> None:
    """Let the window finish its layout and painting, for what has no condition to wait for."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QtWidgets.QApplication.processEvents()
        time.sleep(0.01)


def xdotool(*args: object) -> str:
    done = subprocess.run(["xdotool", *map(str, args)], check=False, capture_output=True, text=True, timeout=10)
    return done.stdout.strip()


def active_window() -> str:
    """The X11 id of the window the window manager gives the keyboard to ("" while there is none)."""
    return xdotool("getactivewindow")


def move_to(pos: QtCore.QPoint) -> None:
    xdotool("mousemove", pos.x(), pos.y())
    wait_for(lambda: QtGui.QCursor.pos() == pos, f"the mouse did not reach {pos}")


def centre(widget: QtWidgets.QWidget) -> QtCore.QPoint:
    assert widget.isVisible(), f"{widget.accessibleName() or widget} is hidden"
    return widget.mapToGlobal(widget.rect().center())


def click(widget: QtWidgets.QWidget) -> None:
    move_to(centre(widget))
    xdotool("click", 1)


def button(parent: QtWidgets.QWidget, text: str) -> QtWidgets.QAbstractButton:
    return next(b for b in parent.findChildren(QtWidgets.QAbstractButton) if b.text() == text)


def on_screen(widget: QtWidgets.QWidget, name: str) -> np.ndarray:
    """The pixels of ``widget`` as they are on the screen, rows x columns x (red, green, blue)."""
    top_left = widget.mapToGlobal(QtCore.QPoint(0, 0))
    # window 0 is the whole screen: what the X server shows, whatever Qt believes it painted
    shot = widget.screen().grabWindow(0, top_left.x(), top_left.y(), widget.width(), widget.height())
    if folder := os.environ.get("PET_PDV_SCREENSHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        assert shot.save(str(Path(folder) / f"{name}.png"))
    image = shot.toImage().convertToFormat(QtGui.QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return rows[:, : image.width() * 3].reshape(image.height(), image.width(), 3).copy()


def colours(pixels: np.ndarray) -> int:
    return len(np.unique(pixels.reshape(-1, 3), axis=0))


@pytest.fixture(params=sorted(PALETTES))
def theme(request) -> str:
    return request.param


@pytest.fixture
def open_window() -> Iterator[Callable[[str], ViewerWindow]]:
    """Opens the viewer on the demo data and waits until it is on the screen and has the keyboard."""
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert isinstance(app, QtWidgets.QApplication)
    windows: list[ViewerWindow] = []

    def open_it(name: str = "dark") -> ViewerWindow:
        apply_theme(app, PALETTES[name])
        vm, window = build(theme=name)
        windows.append(window)
        assert vm.load_demo(), vm.error
        window.show()
        wait_for(lambda: active_window() == str(int(window.winId())), "the window did not open and get the focus")
        wait_for(window.isActiveWindow, "Qt was not told that the window is active")
        settle()
        return window

    yield open_it
    for window in windows:
        window.close()
        window.deleteLater()
    settle(0.1)


@pytest.fixture
def window(open_window) -> ViewerWindow:
    return open_window("dark")


def assert_image_matches_data(window: ViewerWindow, name: str) -> None:
    """The image on the screen is bright where the data is high: drawn, and in the right place."""
    image, glw, vb = need(window.vm.pane.image), window.pane.glw, window.pane.plot.vb
    screen = on_screen(glw, name).astype(float).mean(axis=2)
    seen = np.empty(image.data.shape)
    for row, col in np.ndindex(image.data.shape):  # the middle of every data pixel
        x = image.x0 + (col + 0.5) * image.width / image.data.shape[1]
        y = image.y0 + (row + 0.5) * image.height / image.data.shape[0]
        at = glw.mapFromScene(vb.mapViewToScene(QtCore.QPointF(x, y)))
        seen[row, col] = screen[at.y(), at.x()]
    assert seen.std() > 1, "the image is one flat colour"
    # about 0.9: brightness does not grow evenly along a colour map. Near 0 when the image is missing
    match = np.corrcoef(seen.ravel(), image.data.ravel())[0, 1]
    assert match > 0.8, f"the image on the screen does not look like the data (correlation {match:.2f})"


def test_the_window_opens_through_the_x11_plugin(window):
    assert QtGui.QGuiApplication.platformName() == "xcb"
    assert need(window.windowHandle()).isExposed()
    assert xdotool("getwindowname", int(window.winId())) == window.windowTitle()


def test_every_part_of_the_window_is_drawn_on_the_screen(open_window, theme):
    window = open_window(theme)
    on_screen(window, f"window-{theme}")
    # text and icons are anti-aliased, so a part that shows any has many colours; an empty one has a few
    for name, part in (("rail", window.rail), ("toolbar", window.toolbar), ("levels", window.level_control)):
        assert part.isVisible(), f"{name} is hidden"
        assert colours(on_screen(part, f"{name}-{theme}")) > 20, f"{name} looks empty"
    assert_image_matches_data(window, f"image-{theme}")


def test_the_light_theme_is_lighter_on_the_screen_than_the_dark_one(open_window):
    brightness = {name: float(on_screen(open_window(name), f"theme-{name}").mean()) for name in ("dark", "light")}
    assert brightness["light"] > brightness["dark"] + 50


def test_clicking_an_image_type_shows_it(window):
    click(button(window.mode_control, "Viewgram"))
    wait_for(lambda: window.vm.pane.slice_mode is SliceMode.VIEWGRAM, "the click did not choose Viewgram")
    settle()
    assert_image_matches_data(window, "viewgram")


def test_clicking_next_moves_the_slice(window):
    pane = window.vm.pane
    start = pane.dimension("axial").value
    click(button(window.dim_controls["axial"], "›"))
    wait_for(lambda: pane.dimension("axial").value == start + 1, "the click did not move the axial position")


def test_keyboard_shortcuts_work_as_soon_as_the_window_opens(window):
    pane = window.vm.pane
    segment = pane.dimension("segment").value
    xdotool("key", "Page_Up")
    wait_for(lambda: pane.dimension("segment").value == segment + 1, "Page Up did not change the segment")
    xdotool("key", "space")
    wait_for(lambda: pane.playing, "Space did not start the animation")
    xdotool("key", "space")
    wait_for(lambda: not pane.playing, "Space did not stop the animation")


def test_the_value_under_the_mouse_is_shown_only_over_the_image(window):
    image = window.pane.plot.vb
    middle = window.pane.glw.mapToGlobal(window.pane.glw.mapFromScene(image.sceneBoundingRect().center()))
    move_to(middle)
    wait_for(lambda: window.vm.pane.readout != (), "no value under the mouse")
    wait_for(window.pane.readout.isVisible, "the value is not shown")
    move_to(centre(window.mode_control))
    wait_for(lambda: window.vm.pane.readout == (), "the value stayed after the mouse left the image")


def test_a_typed_level_goes_to_the_box_and_not_to_the_shortcuts(window):
    pane = window.vm.pane
    edit = window.level_edits["high"]
    click(edit)
    wait_for(edit.hasFocus, "the click did not put the cursor in the Max box")
    xdotool("key", "ctrl+a")
    xdotool("type", "l")  # L locks the levels, except while typing
    wait_for(lambda: edit.text() == "l", "the letter was not typed into the box")
    assert pane.level_mode is LevelMode.ADAPTIVE
    xdotool("key", "ctrl+a")
    xdotool("type", "123")
    xdotool("key", "Return")
    wait_for(lambda: pane.level_mode is LevelMode.LOCKED, "Enter did not lock the levels")
    assert need(pane.levels)[1] == 123


def test_dragging_the_colour_bar_changes_the_top_level(window):
    pane, hist = window.vm.pane, window.pane.hist
    low, high = need(pane.levels)

    def bar_at(level: float) -> QtCore.QPoint:
        x = hist.vb.sceneBoundingRect().center().x()
        y = hist.vb.mapViewToScene(QtCore.QPointF(0.0, level)).y()
        return window.pane.glw.mapToGlobal(window.pane.glw.mapFromScene(QtCore.QPointF(x, y)))

    start, end = bar_at(high), bar_at((low + high) / 2)
    move_to(start)
    xdotool("mousedown", 1)
    settle(0.1)
    for step in range(1, 11):  # a hand moves through the positions in between
        move_to(start + (end - start) * step / 10)
    xdotool("mouseup", 1)
    wait_for(lambda: pane.level_mode is LevelMode.LOCKED, "the drag did not set the levels")
    new_low, new_high = need(pane.levels)
    assert new_low == pytest.approx(low, abs=(high - low) * 0.02)
    assert new_high == pytest.approx((low + high) / 2, abs=(high - low) * 0.05)
