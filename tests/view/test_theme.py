# SPDX-License-Identifier: Apache-2.0
"""Colour scheme and stylesheet: pure Python, runs without Qt."""

import re

import pytest

from pet_projection_data_visualization.view import theme
from pet_projection_data_visualization.view.theme import (
    DARK,
    LIGHT,
    PALETTES,
    TEXT_PAIRS,
    Palette,
    build_stylesheet,
    contrast_ratio,
)

HEX = re.compile(r"^#[0-9a-f]{6}$")


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
def test_every_token_is_a_hex_colour(palette: Palette):
    colours = theme.palette_colours(palette)
    assert colours and all(HEX.match(v) for v in colours.values()), colours


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
@pytest.mark.parametrize(("fg", "bg"), TEXT_PAIRS)
def test_text_pairs_meet_wcag_aa(palette: Palette, fg, bg):
    ratio = contrast_ratio(getattr(palette, fg), getattr(palette, bg))
    assert ratio >= 4.5, f"{palette.name}: {fg} on {bg} is {ratio:.2f}:1"


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
def test_surfaces_are_distinguishable(palette: Palette):
    assert contrast_ratio(palette.canvas, palette.sheet) > 1.1
    assert contrast_ratio(palette.sheet, palette.surface) > 1.04
    assert contrast_ratio(palette.surface, palette.raised) > 1.02
    assert contrast_ratio(palette.surface, palette.border) > 1.1


def test_each_layer_is_lighter_than_the_one_behind_it():
    for palette in PALETTES.values():
        layers = [theme.luminance(c) for c in (palette.canvas, palette.sheet, palette.surface)]
        assert layers == sorted(set(layers)), palette.name


def test_there_are_exactly_two_themes():
    assert set(PALETTES) == {"dark", "light"} == set(theme.SHADOW_ALPHA)


def test_dark_is_dark_and_light_is_light():
    assert theme.luminance(DARK.canvas) < 0.05 < 0.5 < theme.luminance(LIGHT.surface)
    assert theme.DEFAULT_PALETTE is DARK


def test_contrast_ratio_known_values():
    assert contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0)
    assert contrast_ratio("#ffffff", "#000000") == contrast_ratio("#000000", "#ffffff")
    with pytest.raises(ValueError, match="expected #rrggbb"):
        theme.luminance("red")


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
def test_stylesheet_uses_only_palette_colours_and_braces_balance(palette: Palette):
    css = build_stylesheet(palette)
    assert css.count("{") == css.count("}") and "{{" not in css and "}}" not in css
    allowed = set(theme.palette_colours(palette).values())
    used = set(re.findall(r"#[0-9a-fA-F]{6}\b", css))
    assert used <= allowed, f"hard-coded colours: {used - allowed}"
    assert palette.accent in css and palette.surface in css


def test_stylesheet_covers_every_component_object_name():
    css = build_stylesheet(DARK)
    for name in (
        "Sheet",
        "Card",
        "Toolbar",
        "Chip",
        "Tile",
        "Banner",
        "Segmented",
        "EmptyState",
        "TileValue",
        "CardTitle",
    ):
        assert f"#{name}" in css, name
    assert 'segment="true"' in css and 'variant="primary"' in css


def test_light_and_dark_stylesheets_differ_only_in_colours():
    strip = lambda s: re.sub(r"#[0-9a-fA-F]{6}\b", "#X", s)  # noqa: E731
    assert strip(build_stylesheet(DARK)) == strip(build_stylesheet(LIGHT))


def test_theme_module_does_not_import_qt():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(theme))
    roots = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    roots |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not roots & {"PySide6", "pyqtgraph"}


def test_stylesheet_has_no_properties_qt_ignores():
    css = build_stylesheet(DARK)
    for unsupported in ("letter-spacing", "box-shadow", "transition", "gap:"):
        assert unsupported not in css


def test_disabled_slider_rule_uses_valid_subcontrol_order():
    assert "QSlider::sub-page:horizontal:disabled" in build_stylesheet(DARK)
    assert "QSlider:disabled::" not in build_stylesheet(DARK)


def test_disabled_text_and_monospace_rules_exist():
    css = build_stylesheet(DARK)
    assert "QLabel:disabled" in css and "QMenu::item:disabled" in css
    assert "QPlainTextEdit#Mono" in css and "QComboBox::drop-down" not in css


@pytest.mark.parametrize("palette", PALETTES.values(), ids=lambda p: p.name)
def test_subtle_roles_sit_between_the_surface_and_the_strong_ones(palette: Palette):
    # card outlines are quieter than control outlines, but still visible on a card
    assert (
        1.1 < contrast_ratio(palette.surface, palette.border_subtle) < contrast_ratio(palette.surface, palette.border)
    )
    # the chip fill is told apart from the card behind it, and text stays readable on it
    assert contrast_ratio(palette.surface, palette.accent_subtle) > 1.1
    assert ("text", "accent_subtle") in TEXT_PAIRS and ("on_accent", "accent_hover") in TEXT_PAIRS


def test_type_scale_grows_and_is_used():
    assert list(theme.TYPE_SCALE) == sorted(set(theme.TYPE_SCALE))
    css = build_stylesheet(DARK)
    for size in theme.TYPE_SCALE:
        assert f"font-size: {size}px" in css, size


def test_chip_radius_matches_the_chip_height():
    css = build_stylesheet(DARK)
    chip_rule = next(line for line in css.splitlines() if line.startswith("QFrame#Chip {"))
    assert f"border-radius: {theme.CHIP_HEIGHT // 2}px" in chip_rule
