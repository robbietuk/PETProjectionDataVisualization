# SPDX-License-Identifier: Apache-2.0
"""The painted shadows under the raised surfaces, and the light/dark switch, on real (offscreen) Qt."""

import gc
import os
import weakref
from collections.abc import Callable

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtTest, QtWidgets

from helpers import need
from pet_projection_data_visualization.sources import make_demo_source
from pet_projection_data_visualization.view import elevation
from pet_projection_data_visualization.view.elevation import FloatingShadow, ShadowedWidget, shadow_tile
from pet_projection_data_visualization.view.styling import apply_theme
from pet_projection_data_visualization.view.theme import CARD, DARK, FLOATING, LIGHT, PALETTES, SHEET, TOOLBAR
from pet_projection_data_visualization.view.theme_switch import ThemeSwitch
from pet_projection_data_visualization.view.window import ViewerWindow
from pet_projection_data_visualization.viewmodel import ViewerViewModel


@pytest.fixture
def app():
    application = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    assert isinstance(application, QtWidgets.QApplication)
    return application


@pytest.mark.parametrize("ratio", [1.0, 1.5, 2.0])
@pytest.mark.parametrize("level", [CARD, SHEET, TOOLBAR, FLOATING])
def test_the_tile_is_dark_in_the_middle_and_fades_to_nothing(app: QtWidgets.QApplication, level, ratio):
    tile = shadow_tile(level, QtGui.QColor(10, 20, 30, 100), ratio)
    side, middle = tile.width(), tile.width() // 2
    assert side == tile.height() and side % 2 == 1  # one middle pixel to stretch
    across = [tile.pixelColor(x, middle).alpha() for x in range(middle + 1)]
    assert across == sorted(across) and across[0] <= 2
    assert across[-1] == across[-2] == pytest.approx(100 * level.strength, abs=2)
    assert tile.pixelColor(middle, 0).alpha() == across[0] and tile.pixelColor(0, 0).alpha() == 0


def _card_on_white(app: QtWidgets.QApplication):
    host = ShadowedWidget()
    apply_theme(host, DARK)
    host.resize(300, 200)
    card = QtWidgets.QFrame(host)
    card.setGeometry(60, 40, 180, 100)
    host.shadows.add(card, CARD)
    host.show()
    app.processEvents()
    return host, card


def _shade(host: QtWidgets.QWidget, x: int, y: int) -> int:
    image = QtGui.QImage(host.size(), QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QtCore.Qt.GlobalColor.white)
    host.render(image, QtCore.QPoint(), QtGui.QRegion(), QtWidgets.QWidget.RenderFlag.DrawChildren)
    return 255 - image.pixelColor(x, y).red()


def test_a_shadow_lies_around_its_surface_and_follows_it(app: QtWidgets.QApplication):
    host, card = _card_on_white(app)
    below, above, far = _shade(host, 150, 145), _shade(host, 150, 34), _shade(host, 150, 195)
    assert below > above > 0 and far == 0  # the light comes from above
    card.move(60, 80)
    assert _shade(host, 150, 185) > 0 and _shade(host, 150, 42) == 0
    card.hide()
    assert _shade(host, 150, 185) == 0
    host.close()


def test_a_moved_surface_leaves_no_shadow_behind_on_the_screen(app: QtWidgets.QApplication):
    """What the window shows after Qt's own partial repaints is what a full repaint would show."""
    changes: dict[str, Callable[[QtWidgets.QFrame], None]] = {
        "move": lambda card: card.move(20, 60),
        "resize": lambda card: card.resize(90, 60),
        "hide": lambda card: card.hide(),
        "show": lambda card: card.show(),
    }
    # The full repaints come from another window: grabbing the tested one paints it, and that can ask for the very
    # repaint that is tested here
    host, card = _card_on_white(app)
    expected: dict[str, QtGui.QImage] = {}
    for name, change in changes.items():
        change(card)
        expected[name] = host.grab().toImage()
    host.close()

    host, card = _card_on_white(app)
    # The first paint asks for a second one, which would clean up after the move. If this wait is too short, the
    # test only misses such a fault; it does not fail
    QtTest.QTest.qWait(100)
    for name, change in changes.items():
        change(card)
        deadline = QtCore.QDeadlineTimer(5000)  # Qt gathers repaints, and a busy computer is late with them
        while True:
            shown = need(host.screen()).grabWindow(host.winId()).toImage()
            clean = shown == expected[name].convertToFormat(shown.format())
            if clean or deadline.hasExpired():
                break
            QtTest.QTest.qWait(5)
        assert clean, f"the screen still differs from a full repaint after: {name}"
    host.close()


def test_a_shadow_is_blurred_once_per_theme_however_often_it_is_painted(app: QtWidgets.QApplication, monkeypatch):
    made = []
    monkeypatch.setattr(elevation, "shadow_tile", lambda *a: made.append(a) or shadow_tile(*a))
    host, card = _card_on_white(app)
    for width in range(100, 200, 10):
        card.resize(width, 100)
        host.grab()
    assert len(made) == 1
    apply_theme(host, LIGHT)
    host.grab()
    assert len(made) == 2 and made[1][1].alpha() < made[0][1].alpha()
    host.close()


def test_a_closed_host_is_not_left_to_the_garbage_collector(app: QtWidgets.QApplication):
    """The collector may run while Qt goes through all widgets to restyle them, which crashes."""
    gc.disable()
    try:
        host, card = _card_on_white(app)
        gone = weakref.ref(host)
        host.close()
        del host, card
        assert gone() is None
    finally:
        gc.enable()


def test_a_floating_shadow_lies_just_under_its_panel(app: QtWidgets.QApplication):
    host = QtWidgets.QWidget()
    host.resize(300, 200)
    content, panel = QtWidgets.QWidget(host), QtWidgets.QFrame(host)
    panel.setGeometry(50, 50, 100, 60)
    shadow = FloatingShadow(panel, FLOATING)
    host.show()
    shadow.follow()
    order = host.children()
    assert order.index(content) < order.index(shadow) < order.index(panel)
    assert shadow.isVisible() and shadow.geometry().contains(panel.geometry())
    assert host.childAt(48, 48) is not shadow  # the mouse goes through it
    panel.hide()
    shadow.follow()
    assert not shadow.isVisible()
    host.close()


# ---- the light/dark switch ------------------------------------------------------------------------------------
@pytest.fixture
def window(app: QtWidgets.QApplication):
    viewer = ViewerWindow(ViewerViewModel(lambda _source: make_demo_source()))
    viewer.resize(1320, 840)
    viewer.show()
    app.processEvents()
    yield viewer
    viewer.close()
    viewer.deleteLater()  # gone now, not when Python tears the test run down
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_the_switch_is_at_the_right_of_the_top_bar_and_works_without_data(
    window: ViewerWindow, app: QtWidgets.QApplication
):
    switch = window.theme_switch
    at = switch.mapTo(window, QtCore.QPoint(0, 0))
    assert at.y() < 20 and at.x() + switch.width() > window.width() - 40
    for expected in (LIGHT, DARK):
        QtTest.QTest.mouseClick(switch, QtCore.Qt.MouseButton.LeftButton)
        assert window.palette_tokens is expected and window.act_light.isChecked() is (expected is LIGHT)
        assert expected.canvas in window.styleSheet()
    assert not switch.hasFocus()  # Space still plays after a click on it


def test_the_switch_can_be_pressed_with_the_keyboard(window: ViewerWindow):
    window.theme_switch.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    window._on_shortcut(QtCore.Qt.Key.Key_Space)
    assert window.palette_tokens is LIGHT


def test_the_knob_slides_to_the_icon_of_the_theme_in_use(app: QtWidgets.QApplication):
    switch = ThemeSwitch(DARK)
    chosen: list[str] = []
    switch.themeChosen.connect(chosen.append)
    assert switch.knob_position() == 1.0 and switch.isChecked() and "light" in switch.toolTip()
    switch.show()
    switch.set_palette(LIGHT)
    assert chosen == []  # only user input is announced
    deadline = QtCore.QDeadlineTimer(2000)
    while switch.knob_position() > 0.0 and not deadline.hasExpired():
        QtTest.QTest.qWait(10)
    assert switch.knob_position() == 0.0
    assert not switch.isChecked() and "dark" in switch.toolTip()
    switch.close()


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_the_sun_and_the_moon_are_both_drawn(app: QtWidgets.QApplication, theme):
    p = PALETTES[theme]
    switch = ThemeSwitch(p)
    switch.resize(switch.sizeHint())
    image = switch.grab().toImage()
    sun, moon = (16, 16), (image.width() - 19, 18)  # the sun's disc; the moon's lower left, away from the bite
    on, off = (moon, sun) if theme == "dark" else (sun, moon)
    assert image.pixelColor(*on).name() == p.on_accent and image.pixelColor(*off).name() == p.text_muted
    switch.close()


def test_a_flyout_has_a_shadow_only_while_it_is_open(window: ViewerWindow):
    shadow = window.rail._flyout_shadow
    assert not shadow.isVisible()
    window.rail.open("display")
    assert shadow.isVisible() and shadow.geometry().contains(window.rail.flyouts.geometry())
    window.rail.open(None)
    assert not shadow.isVisible()


def test_the_window_stays_usable_on_a_small_laptop(window: ViewerWindow, app: QtWidgets.QApplication):
    window.vm.load("demo")
    app.processEvents()
    assert window.minimumSizeHint().width() <= 1100 and window.minimumSizeHint().height() <= 640


def test_a_deleted_window_gets_no_delayed_calls(app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch):
    """They ran on the deleted window during whatever came next: another test, or the caller's own Qt program."""
    calls = []
    window = ViewerWindow(ViewerViewModel(lambda _source: make_demo_source()))
    monkeypatch.setattr(window.pane, "_on_image_resized", lambda: calls.append("late"))
    window.resize(1320, 840)
    window.show()
    app.processEvents()
    assert window.vm.load("demo")
    window.resize(1420, 900)
    window.grab()  # lays the plots out now, and with that asks for the delayed call
    window._timer.stop()
    window.close()
    window.deleteLater()
    QtCore.QCoreApplication.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    calls.clear()
    app.processEvents()
    assert calls == []


def test_a_shadow_is_left_out_only_where_its_surface_hides_all_that_is_painted(
    app: QtWidgets.QApplication, monkeypatch
):
    """A text that changes on a card asks its host to paint under the card, many times a second: the shadow
    there cannot be seen, so it is not drawn (docs/UPDATE_SPEED.md). Anything that reaches the card's rounded
    corners or its edge still gets the shadow."""
    host, _card = _card_on_white(app)  # the card is at 60, 40 and 180 x 100
    drawn: list[QtCore.QRect] = []
    monkeypatch.setattr(host.shadows, "_paint_one", lambda painter, place, *rest: drawn.append(place))
    r = CARD.radius
    cases = {
        "on the card": (QtCore.QRect(100, 60, 50, 20), 0),
        "all of the card without its corners": (QtCore.QRect(60 + r, 40 + r, 180 - 2 * r, 100 - 2 * r), 0),
        "into a rounded corner": (QtCore.QRect(60 + r - 1, 40 + r, 30, 30), 1),
        "over the card's edge": (QtCore.QRect(200, 60, 60, 20), 1),
        "beside the card": (QtCore.QRect(2, 2, 20, 20), 1),
        "all of the host": (host.rect(), 1),
    }
    for name, (exposed, shadows) in cases.items():
        drawn.clear()
        host.repaint(exposed)
        assert len(drawn) == shadows, name
    host.close()


def test_what_is_painted_on_a_card_leaves_its_shadow_on_the_screen(app: QtWidgets.QApplication):
    host, card = _card_on_white(app)
    card.setObjectName("Card")  # filled by the stylesheet, as every surface with a shadow is
    card.setStyleSheet("")  # have the name looked up
    label = QtWidgets.QLabel("12", card)  # see-through, as the texts on the cards are: its host paints under it
    label.setGeometry(40, 30, 80, 20)
    label.show()
    app.processEvents()
    QtTest.QTest.qWait(50)  # the first paint asks for a second one
    expected = need(host.screen()).grabWindow(host.winId()).toImage()
    assert _shade(host, 150, 145) > 0  # there is a shadow to lose
    for text in ("345", "6", "78901"):
        label.setText(text)
        app.processEvents()
    label.setText("12")
    app.processEvents()
    assert need(host.screen()).grabWindow(host.winId()).toImage() == expected
    host.close()
