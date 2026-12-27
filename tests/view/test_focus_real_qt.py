# SPDX-License-Identifier: Apache-2.0
"""The controls must show that they have the keyboard focus, in both themes and in each state."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from helpers import need
from pet_projection_data_visualization.view import components as ui
from pet_projection_data_visualization.view.styling import apply_theme
from pet_projection_data_visualization.view.theme import PALETTES, Palette, contrast_ratio

MIN_CONTRAST = 3.0  # WCAG 2.2, 2.4.13: between the same pixel with and without the focus
MIN_PIXELS = 40  # about the outline of the smallest thing marked, a slider's handle


def _button(checked: bool = False, **properties: str) -> QtWidgets.QPushButton:
    button = QtWidgets.QPushButton("Load")
    button.setCheckable(checked)
    button.setChecked(checked)
    for name, value in properties.items():
        button.setProperty(name, value)
    return button


def _playing() -> QtWidgets.QWidget:
    button = ui.CompactButton(ui.PAUSE_TEXT)
    button.setProperty("compact", "true")
    button.setCheckable(True)
    button.setChecked(True)
    return button


def _segment(checked: bool, compact: bool = False) -> QtWidgets.QWidget:
    control = ui.SegmentedControl(ui.ChoiceOptions((0, 1), ("Row", "Column")))
    if compact:
        control.set_compact()
    control.set_choice(0 if checked else 1)
    return control


def _switch(on: bool) -> QtWidgets.QWidget:
    switch = ui.Switch("Log")
    switch.setChecked(on)
    return switch


def _slider(value: int) -> QtWidgets.QWidget:
    slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
    slider.setRange(0, 10)
    slider.setValue(value)
    return slider


def _banner() -> QtWidgets.QWidget:
    banner = ui.Banner()
    banner.show_message("Could not read the file")
    return banner


CONTROLS: dict[str, Callable[[], QtWidgets.QWidget]] = {
    "segment, chosen": lambda: _segment(checked=True),
    "segment, not chosen": lambda: _segment(checked=False),
    "compact segment, chosen": lambda: _segment(checked=True, compact=True),
    "compact segment, not chosen": lambda: _segment(checked=False, compact=True),
    "switch, on": lambda: _switch(on=True),
    "switch, off": lambda: _switch(on=False),
    "slider, at the start": lambda: _slider(0),
    "slider, in the middle": lambda: _slider(5),
    "banner's close button": _banner,
    "button": _button,
    "play button, playing": _playing,
    "primary button": lambda: ui.PrimaryButton("Load"),
    "ghost button": lambda: _button(variant="ghost"),
    "rail button": lambda: _button(rail="true"),
    "rail button, checked": lambda: _button(checked=True, rail="true"),
}


@pytest.fixture(scope="module")
def app() -> QtWidgets.QApplication:
    running = QtWidgets.QApplication.instance()
    return running if isinstance(running, QtWidgets.QApplication) else QtWidgets.QApplication([])


@pytest.fixture(params=PALETTES.values(), ids=lambda p: p.name)
def card(app: QtWidgets.QApplication, request: pytest.FixtureRequest) -> Iterator[ui.Card]:
    """An empty card, the surface most controls lie on, in a window of its own."""
    palette = request.param
    assert isinstance(palette, Palette)
    card = ui.Card()
    apply_theme(card, palette)
    yield card
    card.close()
    card.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _colours(widget: QtWidgets.QWidget) -> list[str]:
    image = widget.grab().toImage().convertToFormat(QtGui.QImage.Format.Format_RGB32)
    return [image.pixelColor(x, y).name() for y in range(image.height()) for x in range(image.width())]


def _picture(button: QtWidgets.QPushButton) -> QtGui.QImage:
    """The button as it looks in its window, with what shows through it."""
    window = button.window()
    return window.grab(QtCore.QRect(button.mapTo(window, QtCore.QPoint(0, 0)), button.size())).toImage()


def _around_label(button: QtWidgets.QPushButton) -> set[tuple[int, int]]:
    """The pixels of the button's label as it is drawn, and those next to them."""
    button.setFixedSize(button.size())  # without its label the button would shrink
    text, image = button.text(), _picture(button)
    button.setText("")
    empty = _picture(button)
    button.setText(text)
    label = [
        (x, y)
        for y in range(image.height())
        for x in range(image.width())
        if contrast_ratio(image.pixelColor(x, y).name(), empty.pixelColor(x, y).name()) > 1.5
    ]
    assert label
    return {(x + dx, y + dy) for x, y in label for dx in (-1, 0, 1) for dy in (-1, 0, 1)}


@pytest.mark.parametrize("name", [name for name in CONTROLS if "button" in name or "segment" in name])
def test_the_focus_line_keeps_clear_of_the_label(app: QtWidgets.QApplication, card: ui.Card, name: str):
    control = CONTROLS[name]()
    card.body.addWidget(control, 0, QtCore.Qt.AlignmentFlag.AlignLeft)  # no wider than it needs to be
    card.show()
    card.activateWindow()
    target = card.findChild(QtWidgets.QPushButton)
    assert isinstance(target, QtWidgets.QPushButton)
    app.processEvents()
    target.clearFocus()
    app.processEvents()
    label, without = _around_label(target), _picture(target)

    target.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    app.processEvents()
    focused = _picture(target)
    assert target.hasFocus()
    assert focused != without
    touched = [at for at in label if focused.valid(*at) and focused.pixelColor(*at) != without.pixelColor(*at)]
    assert not touched, "the focus line touches the label"


@pytest.mark.parametrize("name", CONTROLS)
def test_a_control_shows_that_it_has_the_focus(app: QtWidgets.QApplication, card: ui.Card, name: str):
    control = CONTROLS[name]()
    card.body.addWidget(control)
    card.show()
    card.activateWindow()
    target = control if control.focusPolicy() else need(control.findChild(QtWidgets.QPushButton))
    app.processEvents()  # becoming active gives the focus to the first control
    target.clearFocus()
    app.processEvents()
    without, size = _colours(card), target.sizeHint()

    target.setFocus(QtCore.Qt.FocusReason.TabFocusReason)
    app.processEvents()
    assert target.hasFocus()
    changed = {i: contrast_ratio(a, b) for i, (a, b) in enumerate(zip(without, _colours(card), strict=True)) if a != b}
    clear = sum(ratio >= MIN_CONTRAST for ratio in changed.values())
    assert clear >= MIN_PIXELS, f"{len(changed)} pixels change, {clear} of them clearly"
    assert target.sizeHint() == size, "the focus must not move the controls"
