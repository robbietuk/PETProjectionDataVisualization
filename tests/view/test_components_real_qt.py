# SPDX-License-Identifier: Apache-2.0
"""Reusable components under real PySide6 (offscreen). Skipped where Qt is not installed."""

import os

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtGui, QtWidgets

from helpers import need, without_garbage_collection
from pet_projection_data_visualization.view import components as ui
from pet_projection_data_visualization.view.chips import Chip, ChipRow
from pet_projection_data_visualization.view.label_text import ZERO_WIDTH_SPACE, as_plain_text, breakable
from pet_projection_data_visualization.view.metric_grid import MetricGrid
from pet_projection_data_visualization.view.styling import apply_theme, theme_colours
from pet_projection_data_visualization.view.theme import (
    CHIP_HEIGHT,
    DARK,
    LIGHT,
    PALETTES,
    SHADOW_ALPHA,
    Palette,
    contrast_ratio,
)
from pet_projection_data_visualization.viewmodel import (
    COLORMAP_OPTIONS,
    DIM_LABELS,
    SLICE_MODE_OPTIONS,
    AxisRow,
    ImageType,
)
from pet_projection_data_visualization.viewmodel.formatting import LONGEST_METRICS


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("STIR found in /opt/stir", "STIR found in /opt/stir"),
        (r"in C:\Users\robert\miniforge3\stir now", r"in C:\|Users\|robert\|miniforge3\|stir now"),
        ("/home/robert/miniforge3/stir/", "/|home/|robert/|miniforge3/|stir/"),
        ("D:\\" + "x" * 25 + "\\stir", "D:\\|" + "|".join("x" * 25) + "|\\|stir"),
        ("y" * 25, "|".join("y" * 25)),
    ],
)
def test_long_paths_break_after_separators_and_long_names_anywhere(text: str, shown: str):
    assert breakable(text) == shown.replace("|", "\u200b")


@pytest.mark.parametrize(
    "make",
    [lambda: ui.SegmentedControl(SLICE_MODE_OPTIONS), lambda: ui.ChoiceCombo(SLICE_MODE_OPTIONS)],
    ids=["segmented", "combo"],
)
def test_choice_controls_share_one_contract(app: QtWidgets.QApplication, make):
    ctrl = make()
    seen = []
    ctrl.choiceChanged.connect(seen.append)
    ctrl.set_choice(ImageType.VIEWGRAM)
    assert ctrl.choice() is ImageType.VIEWGRAM and seen == []  # programmatic updates never emit


def test_segmented_click_emits_the_value(app: QtWidgets.QApplication):
    ctrl = ui.SegmentedControl(SLICE_MODE_OPTIONS)
    seen = []
    ctrl.choiceChanged.connect(seen.append)
    ctrl._buttons[2].click()
    assert seen == [ImageType.TANGENTIAL] and ctrl.choice() is ImageType.TANGENTIAL
    ctrl.set_choice_enabled(ImageType.SINOGRAM, False)
    assert not ctrl._buttons[0].isEnabled()


def test_combo_activation_emits_the_value(app: QtWidgets.QApplication):
    ctrl = ui.ChoiceCombo(COLORMAP_OPTIONS)
    seen = []
    ctrl.choiceChanged.connect(seen.append)
    ctrl._combo.activated.emit(1)
    assert seen == [COLORMAP_OPTIONS.values[1]]


def test_chip_row_grows_shrinks_and_reuses_widgets(app: QtWidgets.QApplication):
    row = ChipRow()
    row.set_chips(["a", "b", "c"])
    assert row.texts() == ["a", "b", "c"]
    first = row._chips[0]
    row.set_chips(["x"])
    assert row.texts() == ["x"] and row._chips[0] is first and len(row._chips) == 3


def test_metric_grid_fills_wraps_and_hides_extras(app: QtWidgets.QApplication):
    grid = MetricGrid(columns=3)
    grid.set_metrics([("Min", "1"), ("Max", "2"), ("Mean", "3"), ("Std", "4")])
    assert grid.pairs() == [("Min", "1"), ("Max", "2"), ("Mean", "3"), ("Std", "4")]
    grid.set_metrics([("Only", "9")])
    assert grid.pairs() == [("Only", "9")]


def test_banner_shows_hides_and_emits_dismissed(app: QtWidgets.QApplication):
    b = ui.Banner()
    assert b.isHidden()
    b.show_message("boom")
    assert not b.isHidden() and b.label.text() == "boom"
    fired = []
    b.dismissed.connect(lambda: fired.append(1))
    button = b.findChild(QtWidgets.QPushButton)
    need(button).click()
    assert fired == [1]
    b.show_message(None)
    assert b.isHidden()


def test_a_long_name_in_the_banner_breaks_instead_of_widening_it(app: QtWidgets.QApplication):
    b = ui.Banner()
    b.show_message("Could not load it")
    width = b.minimumSizeHint().width()
    for name in ("patient_0123_" * 20 + ".hs", "C:\\scans\\" + "x" * 300, "/scans/" + "y" * 300):
        b.show_message(f"Could not load {name}")
        assert b.minimumSizeHint().width() <= max(width, 200)
        assert b.label.text().replace(ZERO_WIDTH_SPACE, "") == f"Could not load {name}" == b.label.accessibleName()


def test_labels_show_a_tag_in_a_file_name_as_it_is(app: QtWidgets.QApplication):
    name = "scan<b>1</b>.hs"
    banner, copyable = ui.Banner(), ui.CopyableLabel()
    banner.show_message(name)
    copyable.set_message(name)
    plain = QtWidgets.QLabel()
    plain.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    plain.setText(name)
    for label in (banner.label, copyable, ui.ElidedLabel(name)):
        assert label.textFormat() is QtCore.Qt.TextFormat.PlainText and label.text() == name
    assert ui.ElidedLabel(name).sizeHint().width() == plain.sizeHint().width()


@pytest.mark.parametrize("text", ["a & b.hs", "x < 3", "C:\\scans\\a.hs", ""])
def test_text_without_a_tag_needs_no_escaping(text: str):
    assert as_plain_text(text) == text


@pytest.mark.parametrize("text", ["scan<b>1</b> &amp; 2.hs", "two  spaces<br>\nand a line"])
def test_text_with_a_tag_is_shown_as_it_is(app: QtWidgets.QApplication, text: str):
    document = QtGui.QTextDocument()
    document.setHtml(as_plain_text(text))
    assert document.toPlainText() == text


def test_card_title_and_body(app: QtWidgets.QApplication):
    assert ui.Card("Slice").title_label.text() == "SLICE" and ui.Card().title_label.isHidden()
    card = ui.Card("x")
    card.body.addWidget(QtWidgets.QLabel("hi"))
    assert card.body.count() == 1


def test_a_long_card_title_wraps_instead_of_widening_the_card(app: QtWidgets.QApplication):
    short, long = ui.Card("TOF profile"), ui.Card("TOF profile of the frozen LOR (click or Esc releases)")
    assert long.title_label.wordWrap()
    assert long.minimumSizeHint().width() <= short.minimumSizeHint().width() + 40


@pytest.mark.parametrize("style", ["Fusion", "Windows"])
def test_compact_buttons_are_as_wide_as_their_text_in_any_style(app: QtWidgets.QApplication, style):
    """Fusion and the Windows styles make a push button with text at least 75-80 px wide; a row of
    ‹ › ▶ and Bin | Sum | Mean | Max then made the window wider than a laptop screen (Windows CI)."""
    if style.lower() not in [k.lower() for k in QtWidgets.QStyleFactory.keys()]:  # noqa: SIM118 - a static method of Qt, not a dict
        pytest.skip(f"no {style} style here")
    old_style, old_sheet = app.style().name(), app.styleSheet()
    with without_garbage_collection():
        app.setStyleSheet("")
        app.setStyle(style)
    try:
        for text in ("‹", "›", ui.PLAY_TEXT, ui.PAUSE_TEXT, "Bin"):
            plain, compact = QtWidgets.QPushButton(text), ui.CompactButton(text)
            limit = compact.fontMetrics().horizontalAdvance(text) + 2 * ui.COMPACT_BUTTON_PAD
            assert compact.sizeHint().width() <= limit < plain.sizeHint().width()
            assert compact.minimumSizeHint().width() <= limit
            assert compact.sizeHint().height() == plain.sizeHint().height()
        row = ui.AxisRowControl(ui.SegmentedControl(SLICE_MODE_OPTIONS))
        for b in (row._prev, row._next, row.play_button):
            assert isinstance(b, ui.CompactButton) and b.sizeHint().width() < 60
        # the stylesheet's own (smaller) width is kept
        with without_garbage_collection():
            app.setStyleSheet("QPushButton { padding: 0 1px; min-width: 4px; border: 1px solid gray; }")
        b, plain = ui.CompactButton("Bin"), QtWidgets.QPushButton("Bin")
        assert b.sizeHint().width() == plain.sizeHint().width()
    finally:
        with without_garbage_collection():
            app.setStyle(old_style)
            app.setStyleSheet(old_sheet)


def test_empty_state_actions_call_back(app: QtWidgets.QApplication):
    es = ui.EmptyState("t", "h")
    hits = []
    btn = es.add_action("Go", lambda: hits.append(1), primary=True)
    btn.click()
    assert hits == [1] and btn.property("variant") == "primary"


def test_empty_state_keeps_qwidget_actions(app: QtWidgets.QApplication):
    """The button row must not shadow QWidget.actions() (it used to be stored as ``self.actions``)."""
    es = ui.EmptyState("t", "h")
    btn = es.add_action("Go", lambda: None)
    assert es.actions() == [] and es.action_row.indexOf(btn) == 0


def test_axis_row_emits_only_for_user_input(app: QtWidgets.QApplication):
    ctrl = ui.AxisRowControl()
    seen, steps, plays = [], [], []
    ctrl.userChanged.connect(seen.append)
    ctrl.stepRequested.connect(steps.append)
    ctrl.playClicked.connect(lambda: plays.append(True))
    ctrl.show_row(AxisRow("axial", "Axial position", 0, 7, 3, True, True, "Play through axial position 0 to 7", False))
    assert seen == [] and ctrl._spin.value() == 3 and ctrl._slider.maximum() == 7
    assert ctrl.play_button.text() == ui.PLAY_TEXT and ctrl.play_button.toolTip().startswith("Play through")
    ctrl._spin.setValue(5)
    assert seen == [5] and ctrl._slider.value() == 5
    ctrl._prev.click()
    ctrl._next.click()
    ctrl.play_button.click()
    assert steps == [-1, 1] and plays == [True]


def test_axis_row_shows_playing_disabled_and_the_ends_of_the_range(app: QtWidgets.QApplication):
    ctrl = ui.AxisRowControl(extra=QtWidgets.QLabel("extra"))
    ctrl.show_row(AxisRow("tof", "TOF bin", 0, 4, 0, True, True, "", True))
    assert ctrl.play_button.isChecked() and ctrl.play_button.text() == ui.PAUSE_TEXT
    assert not ctrl._prev.isEnabled() and ctrl._next.isEnabled()  # at the first bin
    ctrl.show_row(AxisRow("tof", "TOF bin", 0, 4, 2, False, False, "choose Bin", False))
    assert not ctrl._spin.isEnabled() and not ctrl.play_button.isEnabled() and need(ctrl.extra).isEnabled()
    assert ctrl.play_button.toolTip() == "choose Bin" and not ctrl._prev.isEnabled()


def test_a_longer_axis_name_keeps_the_rows_lined_up(app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch):
    def widths() -> set[int]:
        rows = [ui.AxisRowControl() for _ in DIM_LABELS]
        for row, (name, label) in zip(rows, DIM_LABELS.items(), strict=True):
            row.show_row(AxisRow(name, label, 0, 4, 2, True, True, "", False))
        return {row._label.sizeHint().width() for row in rows}

    before = widths()
    monkeypatch.setitem(DIM_LABELS, "tof", "Time-of-flight difference bin")
    after = widths()
    assert len(before) == len(after) == 1 and min(after) > max(before)


def test_apply_theme_installs_stylesheet_and_colours(app: QtWidgets.QApplication):
    window = QtWidgets.QWidget()
    inside = QtWidgets.QWidget(window)
    for pal in (DARK, LIGHT):
        apply_theme(window, pal)
        assert pal.accent in window.styleSheet()
        assert theme_colours(inside).window().color().name() == pal.canvas
        assert theme_colours(inside).shadow().color().alpha() == SHADOW_ALPHA[pal.name]


def test_apply_theme_sets_disabled_text_colour(app: QtWidgets.QApplication):
    from PySide6 import QtGui

    window = QtWidgets.QWidget()
    apply_theme(window, DARK)
    c = theme_colours(window).color(QtGui.QPalette.ColorGroup.Disabled, QtGui.QPalette.ColorRole.WindowText)
    assert c.name() == DARK.text_muted


def _settle(app: QtWidgets.QApplication, widget):
    widget.show()
    for _ in range(3):
        app.processEvents()


@pytest.mark.parametrize("text", ["axial 11", "Sinogram segment -12, axial 140, TOF bin 33 of 33 (Sum)"])
def test_chip_is_never_smaller_than_its_text(app: QtWidgets.QApplication, text):
    chip = Chip(text)
    apply_theme(chip, DARK)
    _settle(app, chip)
    metrics = chip.label.fontMetrics()
    assert chip.sizeHint().height() >= max(CHIP_HEIGHT, metrics.height())
    assert chip.height() >= CHIP_HEIGHT
    assert chip.label.width() >= metrics.horizontalAdvance(text)
    assert chip.label.height() >= metrics.height()
    chip.close()


def test_chip_row_keeps_its_size_beside_a_long_title(app: QtWidgets.QApplication):
    header = QtWidgets.QWidget()
    apply_theme(header, DARK)
    row = QtWidgets.QHBoxLayout(header)
    title = ui.YieldingLabel("a very long data set title " * 8)
    chips = ChipRow()
    chips.set_chips(["Sinogram", "segment 0", "axial 11", "TOF bin 4"])
    row.addWidget(title, 1)
    row.addWidget(chips)
    header.resize(500, 40)
    _settle(app, header)
    assert chips.width() >= chips.sizeHint().width()
    for chip in chips._chips:
        assert chip.label.width() >= chip.label.fontMetrics().horizontalAdvance(chip.label.text())
    assert title.is_elided() and title.toolTip() == title.text()
    header.close()


def test_only_the_longest_chips_are_shortened_when_they_do_not_fit(app: QtWidgets.QApplication):
    row = ChipRow()
    apply_theme(row, DARK)
    long = "Levels locked 0.123 - 1.23e+03"
    row.set_chips(["Sinogram", long, "TOF bin 4"])
    _settle(app, row)
    whole = row.sizeHint().width()
    assert row.minimumSizeHint().width() < whole - 50
    row.resize(whole, 30)
    _settle(app, row)
    assert not any(chip.label.is_elided() for chip in row._chips)
    row.resize(whole - 50, 30)
    _settle(app, row)
    assert [chip.label.is_elided() for chip in row._chips] == [False, True, False]
    assert row._chips[1].label.toolTip() == long and row.texts()[1] == long
    assert row._chips[-1].geometry().right() < row.width()
    row.set_chips(["Sinogram", "short"])
    _settle(app, row)
    assert not any(chip.label.is_elided() for chip in row._chips)
    row.close()


def test_elided_label_keeps_its_text_and_only_elides_when_short_of_space(app: QtWidgets.QApplication):
    label = ui.ElidedLabel("short")
    label.resize(400, 30)
    _settle(app, label)
    assert not label.is_elided() and label.toolTip() == ""
    label.setText("much longer text than fits in a few pixels")
    label.resize(60, 30)
    app.processEvents()
    assert label.is_elided() and label.text() == "much longer text than fits in a few pixels"
    assert label.minimumSizeHint().width() < label.sizeHint().width()
    label.close()


def test_metric_grid_reflows_into_balanced_rows_when_narrow(app: QtWidgets.QApplication):
    holder = QtWidgets.QWidget()  # a top-level layout would pin the grid's minimum
    apply_theme(holder, DARK)
    grid = MetricGrid(columns=6, parent=holder)
    grid.set_metrics([(f"Name {i}", f"{i * 1000.5:.4g}") for i in range(6)])
    grid.resize(1200, 80)
    _settle(app, holder)
    assert grid.column_count() == 6
    narrow = grid.minimumSizeHint().width()
    assert narrow < grid.sizeHint().width()
    grid.resize(narrow, 200)
    app.processEvents()
    assert grid.column_count() == 3  # 3 + 3, not 4 + 2
    assert [p[0] for p in grid.pairs()] == [f"Name {i}" for i in range(6)]
    grid.resize(1200, 80)
    app.processEvents()
    assert grid.column_count() == 6
    holder.close()


def test_metric_grid_keeps_its_rows_whatever_the_values(app: QtWidgets.QApplication):
    """#457: the picture above it changed height from slice to slice."""
    holder = QtWidgets.QWidget()
    apply_theme(holder, DARK)
    grid = MetricGrid(columns=6, parent=holder, longest=LONGEST_METRICS)
    names = ("Min", "Max", "Mean", "Std", "Sum", "Non-zero")
    slices = [[(name, value) for name in names] for value in ("0", *LONGEST_METRICS, "12.5")]
    grid.set_metrics(slices[0])
    _settle(app, holder)
    seen = set()
    all_six = grid._row_width(6)
    for width in range(all_six - 40, all_six + 20):
        grid.resize(width, 200)
        rows = set()
        for pairs in slices:
            grid.set_metrics(pairs)
            app.processEvents()
            rows.add((grid.column_count(), grid.sizeHint().height()))
        assert len(rows) == 1, width
        seen |= rows
    assert {columns for columns, _ in seen} == {3, 6}
    holder.close()


def _metric_grid(app: QtWidgets.QApplication, holder: QtWidgets.QWidget) -> MetricGrid:
    apply_theme(holder, DARK)
    grid = MetricGrid(columns=6, parent=holder, longest=LONGEST_METRICS)
    grid.set_metrics([("Min", "0")] * 6)
    _settle(app, holder)
    return grid


def test_metric_grid_has_room_for_every_number_in_the_fonts_it_may_get(app: QtWidgets.QApplication):
    holder = QtWidgets.QWidget()
    grid = _metric_grid(app, holder)
    installed = set(QtGui.QFontDatabase.families())
    for family in installed & {"Inter", "Segoe UI", "Helvetica Neue", "Arial", "DejaVu Sans", "FreeSans", "Loma"}:
        holder.setStyleSheet(f"QLabel {{ font-family: '{family}'; font-size: 15px; font-weight: 600; }}")
        grid.set_metrics([("Min", "0")] * 6)
        app.processEvents()
        reserved = grid._tile_width()
        for value in ("-0.0009444", "-0.0004443", "100.0 %", "-6.485e+06", "-4.444e+44", "-1.235e-38"):
            grid.set_metrics([("Min", value)] * 6)
            app.processEvents()
            assert grid._tile_width() == reserved, (family, value)
    holder.close()


def test_metric_grid_measures_its_longest_numbers_once_per_font_and_screen_scale(
    app: QtWidgets.QApplication, monkeypatch: pytest.MonkeyPatch
):
    """It is asked at every slice, and measuring took 2 ms."""

    class Counted(tuple[str, ...]):
        times = 0

        def __iter__(self):
            Counted.times += 1
            return super().__iter__()

    holder = QtWidgets.QWidget()
    grid = _metric_grid(app, holder)
    grid._longest = Counted(LONGEST_METRICS)
    for value in ("1", "-0.0009444", "12.5"):
        grid.set_metrics([("Min", value)] * 6)
        app.processEvents()
    assert Counted.times == 0  # measured when the grid was shown
    before = grid._tile_width()
    holder.setStyleSheet("QLabel { font-size: 30px; }")
    app.processEvents()
    assert grid._tile_width() > before + 50 and Counted.times == 1
    monkeypatch.setattr(grid._tiles[0].value, "devicePixelRatioF", lambda: 1.5)
    grid._tile_width()
    grid._tile_width()
    assert Counted.times == 2
    holder.close()


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
def test_hint_text_in_a_box_meets_wcag_aa(app: QtWidgets.QApplication, palette: Palette):
    """#462: Qt's own colour for it is the text colour, half transparent."""
    holder = QtWidgets.QWidget()
    box = QtWidgets.QLineEdit(holder)
    apply_theme(holder, palette)
    _settle(app, holder)
    hint = box.palette().color(QtGui.QPalette.ColorRole.PlaceholderText)
    assert hint.alpha() == 255 and contrast_ratio(hint.name(), palette.raised) >= 4.5
    holder.close()


def test_side_panel_narrows_to_its_content_but_never_cuts_it_off(app: QtWidgets.QApplication):
    content = QtWidgets.QWidget()
    col = QtWidgets.QVBoxLayout(content)
    wide = QtWidgets.QWidget()
    wide.setMinimumWidth(250)  # explicit, so the test does not depend on the font
    col.addWidget(wide)
    panel = ui.SidePanel(content, max_width=500)
    apply_theme(panel, DARK)
    assert panel.horizontalScrollBarPolicy() == QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert panel.minimumWidth() == 0 and panel.maximumWidth() == 500  # not a fixed width
    assert content.minimumSizeHint().width() < panel.minimumSizeHint().width() <= 500
    assert panel.sizeHint().width() == 500
    holder = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(holder)
    row.addWidget(panel)
    row.addWidget(QtWidgets.QWidget(), 1)
    holder.resize(100, 200)  # narrower than the content
    _settle(app, holder)
    assert panel.width() >= panel.minimumSizeHint().width()
    assert panel.viewport().width() >= content.minimumSizeHint().width()
    assert panel.width() < 500  # it narrowed
    holder.close()


def test_side_panel_widens_past_its_maximum_rather_than_cut_off_wider_content(app: QtWidgets.QApplication):
    """With large fonts the content can need more than ``max_width``: the panel grows instead of clipping."""
    content = QtWidgets.QWidget()
    col = QtWidgets.QVBoxLayout(content)
    wide = QtWidgets.QWidget()
    wide.setMinimumWidth(600)
    col.addWidget(wide)
    panel = ui.SidePanel(content, max_width=500)
    apply_theme(panel, DARK)
    holder = QtWidgets.QWidget()
    row = QtWidgets.QHBoxLayout(holder)
    row.addWidget(panel)
    row.addWidget(QtWidgets.QWidget(), 1)
    holder.resize(300, 200)
    _settle(app, holder)
    assert panel.minimumSizeHint().width() > 600
    assert panel.maximumWidth() >= panel.minimumSizeHint().width()
    assert panel.viewport().width() >= content.minimumSizeHint().width()  # nothing cut off on the right
    wide.setMinimumWidth(200)  # content narrows again (e.g. a smaller font)
    for _ in range(3):
        app.processEvents()
    assert panel.maximumWidth() == 500  # back to the configured maximum
    holder.resize(1200, 200)
    for _ in range(3):
        app.processEvents()
    assert panel.width() == 500
    holder.close()


@pytest.mark.parametrize("buttons", [True, False])
def test_the_number_in_a_spin_box_has_room(app: QtWidgets.QApplication, buttons):
    """Qt 6.11.3 and 6.12.0 give the text of a box without buttons one pixel."""
    box = ui.SpinBox()
    apply_theme(box, DARK)
    box.setProperty("compact", "true")
    if not buttons:
        box.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
    box.setRange(0, 9999)
    box.setValue(9999)
    box.resize(64, 27)
    box.show()
    app.processEvents()
    text = box.lineEdit()
    assert text.width() >= text.fontMetrics().horizontalAdvance("9999") and box.rect().contains(text.geometry())
    box.close()


def test_the_tooltip_of_an_elided_label_follows_its_text(app: QtWidgets.QApplication):
    label = ui.ElidedLabel("patient_A " * 20)
    label.resize(100, 30)
    _settle(app, label)
    assert label.toolTip() == label.text()
    label.setText("patient_B " * 20)  # the same size: no resize event
    assert label.toolTip() == "patient_B " * 20
    label.setText("B")
    assert label.toolTip() == ""
    label.setText("<b>patient_C</b> " * 20)
    assert "&lt;b&gt;patient_C" in label.toolTip()
    label.close()


def test_a_label_can_have_a_tooltip_that_its_text_does_not_say(app: QtWidgets.QApplication):
    label = ui.ElidedLabel()
    label.set_text_and_details("scan.hs", "/data/<b>1</b>/scan.hs")
    label.resize(400, 30)
    _settle(app, label)
    assert label.text() == "scan.hs" and not label.is_elided()
    assert "/data/&lt;b&gt;1&lt;/b&gt;/scan.hs" in label.toolTip()
    label.setText("demo")  # the details were about the other text
    assert label.toolTip() == ""
    label.close()
