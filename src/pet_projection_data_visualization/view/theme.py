# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Colour scheme and style tokens (no Qt import, so palettes and stylesheet are unit-tested anywhere).

Every colour in the UI comes from a ``Palette``; no widget hard-codes a colour. ``build_stylesheet``
turns a palette into one Qt stylesheet, and the plots read the same palette.
"""

from __future__ import annotations

from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Palette:
    name: str
    # surfaces, from the back to the front; each is told apart from the one behind it by its fill
    canvas: str  # the window: top bar, rail, status bar
    sheet: str  # the one main work area, with the image
    surface: str  # what is raised above the sheet: profile cards, slice toolbar, flyouts, menus
    raised: str  # inputs, buttons, tracks
    edge: str  # the light outline of sheet and cards; in the dark theme it does most of what a shadow does
    border: str  # control outlines (inputs, buttons, tracks)
    border_subtle: str  # dividers and quiet outlines
    shadow: str  # shadows under sheet and cards (see SHADOW_ALPHA)
    # text
    text: str
    text_muted: str
    # accent and states
    accent: str  # fills: primary action, chosen segment, switched on
    accent_hover: str
    on_accent: str  # text on accent fills
    accent_subtle: str  # tinted fill behind ``text`` (chips, hovered menu items)
    ring: str  # accent as a line on a surface: focus, sliders, draggable line
    danger: str
    on_danger: str
    success: str
    # plots
    plot_axis: str
    plot_grid: str
    curve: str
    marker: str
    halo: str  # under the lines on the image, light under dark ones: they show on every part of a colour map


DARK = Palette(
    name="dark",
    canvas="#161616",
    sheet="#212121",
    surface="#2e2e2e",
    raised="#3a3a3a",
    edge="#3f3f3f",
    border="#565656",
    border_subtle="#444444",
    shadow="#000000",
    text="#ededed",
    text_muted="#b4b4b4",
    accent="#0e6f7d",
    accent_hover="#137f8e",
    on_accent="#ffffff",
    accent_subtle="#24474d",
    ring="#62c6d3",
    danger="#ff8f87",
    on_danger="#2a0a08",
    success="#6fd67c",
    plot_axis="#b4b4b4",
    plot_grid="#444444",
    curve="#62c6d3",
    marker="#ffb454",
    halo="#161616",
)

LIGHT = Palette(
    name="light",
    canvas="#cfd9e2",
    sheet="#f4f8fb",
    surface="#ffffff",
    raised="#e9eff4",
    edge="#ffffff",
    border="#b9c7d2",
    border_subtle="#dbe4eb",
    shadow="#14232e",
    text="#14232e",
    text_muted="#40535f",
    accent="#0b5f6b",
    accent_hover="#0f7280",
    on_accent="#ffffff",
    accent_subtle="#d6e6ea",
    ring="#0b5f6b",
    danger="#b3261e",
    on_danger="#ffffff",
    success="#1a7f37",
    plot_axis="#40535f",
    plot_grid="#dbe4eb",
    curve="#0b5f6b",
    marker="#b45309",
    halo="#ffffff",
)

PALETTES = {p.name: p for p in (DARK, LIGHT)}
DEFAULT_PALETTE = DARK

# spacing / shape tokens (px)
RADIUS_SHEET = 20
RADIUS_TOOLBAR = 18
RADIUS = 16  # cards
RADIUS_SMALL = 8  # controls
GAP = 12  # between groups of controls
PAD = 16  # inside cards
GUTTER = 16  # around the sheet and between raised surfaces: room for their shadows


@dataclass(frozen=True)
class Elevation:
    """The shadow of one kind of surface (px): how soft, how far down, how strong, and the corner radius."""

    blur: int
    offset: int
    strength: float
    radius: int


# How high a surface seems to lie. The window shows at most four shadows (sheet, two profile cards, slice
# toolbar) and one more under an open flyout or menu: more would only be noise.
CARD = Elevation(blur=16, offset=5, strength=0.75, radius=RADIUS)
SHEET = Elevation(blur=20, offset=6, strength=0.85, radius=RADIUS_SHEET)
TOOLBAR = Elevation(blur=22, offset=7, strength=1.0, radius=RADIUS_TOOLBAR)
FLOATING = Elevation(blur=32, offset=12, strength=1.25, radius=RADIUS)
SHADOW_ALPHA = {DARK.name: 150, LIGHT.name: 60}  # 0-255; a dark surface needs a stronger shadow to show one

CHIP_HEIGHT = 24  # header chips are pills: radius CHIP_HEIGHT / 2
FONT_FAMILY = '"Inter", "Segoe UI Variable Text", "Segoe UI", "SF Pro Text", "Helvetica Neue", Arial, sans-serif'
MONO_FAMILY = '"JetBrains Mono", "Cascadia Mono", "SF Mono", Menlo, Consolas, monospace'
# type scale (px)
FONT_SIZE_SMALL = 11  # captions: card titles, tile labels
FONT_SIZE = 13  # body
FONT_SIZE_LARGE = 15  # tile values
FONT_SIZE_TITLE = 17  # the data set title
FONT_SIZE_DISPLAY = 22  # empty-state heading
TYPE_SCALE = (FONT_SIZE_SMALL, FONT_SIZE, FONT_SIZE_LARGE, FONT_SIZE_TITLE, FONT_SIZE_DISPLAY)

# (foreground, background) pairs that must stay readable; checked by the tests
TEXT_PAIRS = (
    ("text", "canvas"),
    ("text", "sheet"),
    ("text", "surface"),
    ("text", "raised"),
    ("text_muted", "canvas"),
    ("text_muted", "sheet"),
    ("text_muted", "surface"),
    ("text_muted", "raised"),
    ("on_accent", "accent"),
    ("on_accent", "accent_hover"),
    ("text", "accent_subtle"),
    ("on_danger", "danger"),
    ("ring", "sheet"),
    ("ring", "surface"),
    ("danger", "surface"),
    ("plot_axis", "sheet"),
    ("plot_axis", "surface"),
)


def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    h = hex_colour.lstrip("#")
    if len(h) != 6:
        raise ValueError(f"expected #rrggbb, got {hex_colour!r}")
    r, g, b = (int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * _srgb_to_linear(r) + 0.7152 * _srgb_to_linear(g) + 0.0722 * _srgb_to_linear(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two ``#rrggbb`` colours (1 .. 21)."""
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def palette_colours(p: Palette) -> dict[str, str]:
    return {f.name: getattr(p, f.name) for f in fields(p) if f.name != "name"}


def build_stylesheet(p: Palette) -> str:
    """The stylesheet of the viewer's window and all in it. Widgets opt into variants through the dynamic property
    ``variant`` (``primary``, ``danger``, ``ghost``) and object names (``Card``, ``Chip``, ``Tile``...).

    Depth comes from stacked surfaces: window, sheet, cards, each lighter than the one behind it, with the
    shadows that ``elevation.Shadows`` paints under them (a Qt stylesheet has none). The accent is the only
    saturated colour (selection, primary action, focus, checked state).

    The control with the keyboard focus has a line in the ``ring`` colour, or a filled handle (slider). In the
    light theme an accent fill has that same colour, so ``styling.draw_focus_line`` adds a line inside it.

    The first rule gives every widget a background, so that one from the stylesheet of the caller's program does not
    get between the viewer's texts and their surfaces."""
    return f"""
* {{ font-family: {FONT_FAMILY}; font-size: {FONT_SIZE}px; color: {p.text}; background: transparent;
    selection-background-color: {p.accent}; selection-color: {p.on_accent}; }}
QSizeGrip {{ background: none; }}
QMainWindow, QDialog {{ background: {p.canvas}; }}
QWidget#Root, QWidget#Content, QWidget#TopBar {{ background: {p.canvas}; }}
QFrame#Sheet {{ background: {p.sheet}; border: 1px solid {p.edge}; border-radius: {RADIUS_SHEET}px; }}
QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; border-radius: {RADIUS_SMALL}px; padding: 6px 8px; }}

QMenuBar {{ background: {p.canvas}; color: {p.text}; padding: 4px 8px; }}
QMenuBar::item {{ background: transparent; color: {p.text}; padding: 5px 10px; border-radius: {RADIUS_SMALL}px; }}
QMenuBar::item:selected, QMenuBar::item:pressed {{ background: {p.sheet}; color: {p.text}; }}
QMenu {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: {RADIUS_SMALL + 2}px; padding: 6px; }}
QMenu::item {{ background: transparent; color: {p.text}; padding: 6px 24px 6px 14px; border-radius: {RADIUS_SMALL}px; }}
QMenu::item:selected {{ background: {p.accent_subtle}; color: {p.text}; }}
QMenu::separator {{ height: 1px; background: {p.border_subtle}; margin: 6px 8px; }}

QStatusBar {{ background: {p.canvas}; color: {p.text_muted}; }}
QStatusBar QLabel {{ color: {p.text_muted}; padding: 0 8px; }}
QStatusBar::item {{ border: none; }}

QFrame#Card, QFrame#Toolbar {{ background: {p.surface}; border: 1px solid {p.edge}; border-radius: {RADIUS}px; }}
QFrame#UpdatePanel {{ background: {p.surface}; border: 1px solid {p.edge}; border-radius: {RADIUS}px; }}
QFrame#UpdatePanel QLabel, QWidget#Parts {{ background: transparent; }}
QLabel#PanelTitle {{ font-size: {FONT_SIZE_LARGE}px; font-weight: 600; }}
QProgressBar {{ background: {p.border_subtle}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 4px; }}
QFrame#Toolbar {{ border-radius: {RADIUS_TOOLBAR}px; }}
QFrame#Card QLabel, QFrame#Toolbar QLabel {{ background: transparent; }}
QFrame#PlotColumn[popout="true"] {{ background: {p.sheet}; border: 1px solid {p.edge}; border-radius: {RADIUS_SHEET}px; }}
QFrame#Sidebar {{ background: transparent; border: none; }}
QLabel#CardTitle {{ color: {p.text_muted}; font-size: {FONT_SIZE_SMALL}px; font-weight: 600; }}
QLabel#Muted {{ color: {p.text_muted}; }}
QLabel#Title {{ font-size: {FONT_SIZE_TITLE}px; font-weight: 600; }}
QLabel#PixelReadout, QFrame#Card QLabel#PixelReadout {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border}; border-radius: {RADIUS_SMALL}px;
    padding: 6px 8px; font-family: {MONO_FAMILY}; font-size: {FONT_SIZE - 1}px; }}
QFrame#LevelPanel {{ background: transparent; border: none; }}
QPlainTextEdit#Mono {{ font-family: {MONO_FAMILY}; font-size: {FONT_SIZE - 1}px; }}
QLabel:disabled, QCheckBox:disabled, QMenu::item:disabled {{ color: {p.text_muted}; }}

QFrame#Chip {{ background: {p.accent_subtle}; border: 1px solid {p.border_subtle}; border-radius: {CHIP_HEIGHT // 2}px; }}
QFrame#Chip QLabel {{ background: transparent; color: {p.text}; font-size: {FONT_SIZE_SMALL + 1}px; padding: 0; }}

QFrame#Tile {{ background: transparent; border: none; border-left: 2px solid {p.border_subtle}; }}
QFrame#Tile QLabel {{ background: transparent; }}
QLabel#TileLabel {{ color: {p.text_muted}; font-size: {FONT_SIZE_SMALL}px; }}
QLabel#TileValue {{ font-size: {FONT_SIZE_LARGE}px; font-weight: 600; }}

QFrame#Banner {{ background: {p.danger}; border-radius: {RADIUS_SMALL + 2}px; }}
QFrame#Banner QLabel {{ background: transparent; color: {p.on_danger}; font-weight: 600; }}
QFrame#Banner QPushButton {{ background: transparent; color: {p.on_danger}; border: 2px solid transparent; font-weight: 700; padding: 0 6px; }}
QFrame#Banner QPushButton:focus {{ border-color: {p.on_danger}; }}

QWidget#EmptyState {{ background: transparent; }}
QLabel#EmptyTitle {{ font-size: {FONT_SIZE_DISPLAY}px; font-weight: 600; }}
QLabel#EmptyHint {{ color: {p.text_muted}; }}

QPushButton {{ background: {p.raised}; border: 1px solid {p.border}; border-radius: {RADIUS_SMALL}px; padding: 6px 14px; min-height: 18px; }}
QPushButton:hover {{ border-color: {p.text_muted}; }}
QPushButton:pressed {{ background: {p.border_subtle}; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.surface}; border-color: {p.border_subtle}; }}
QPushButton:checked {{ background: {p.accent}; color: {p.on_accent}; border-color: {p.accent}; }}
QPushButton[variant="primary"] {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {p.accent_hover}, stop:1 {p.accent}); color: {p.on_accent}; border-color: {p.accent}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {p.accent_hover}; border-color: {p.accent_hover}; }}
QPushButton[variant="primary"]:disabled {{ background: {p.border_subtle}; color: {p.text_muted}; border-color: {p.border_subtle}; }}
QPushButton[variant="ghost"] {{ background: transparent; border-color: transparent; }}
QPushButton[variant="ghost"]:hover {{ background: {p.raised}; }}
QPushButton:focus {{ border-color: {p.ring}; }}

QPushButton[segment="true"] {{ background: transparent; border: 1px solid transparent; border-radius: {RADIUS_SMALL - 2}px; padding: 4px 7px; min-height: 16px; color: {p.text_muted}; }}
QPushButton[segment="true"]:hover {{ color: {p.text}; background: {p.surface}; border-color: {p.surface}; }}
QPushButton[segment="true"]:checked {{ background: {p.accent}; color: {p.on_accent}; border-color: {p.accent}; }}
QPushButton[segment="true"]:disabled {{ color: {p.border}; background: transparent; border-color: transparent; }}
QPushButton[segment="true"]:focus {{ border-color: {p.ring}; }}
QFrame#Segmented {{ background: {p.raised}; border: 1px solid {p.border_subtle}; border-radius: {RADIUS_SMALL + 1}px; }}
QPushButton[rail="true"] {{ background: transparent; border-color: transparent; border-radius: {RADIUS_SMALL + 2}px; padding: 12px 2px; }}
QPushButton[rail="true"]:hover {{ background: {p.sheet}; }}
QPushButton[rail="true"]:checked {{ background: {p.surface}; color: {p.text}; border-color: {p.edge}; font-weight: 600; }}
QPushButton[rail="true"]:focus {{ border-color: {p.ring}; }}
QPushButton[align="left"] {{ text-align: left; padding: 4px 8px; }}
QPushButton[compact="true"] {{ padding: 2px 8px; min-width: 12px; min-height: 16px; }}
QPushButton[segment="true"][compact="segment"] {{ padding: 1px 7px; min-height: 14px; }}
QLabel#Peek {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.edge}; border-radius: {RADIUS}px;
    padding: 12px 14px; }}
QLabel#Section {{ color: {p.text_muted}; font-size: {FONT_SIZE_SMALL}px; font-weight: 600; padding-top: 6px; }}
QLabel#Key {{ font-family: {MONO_FAMILY}; font-size: {FONT_SIZE - 1}px; }}
QLabel#StirState {{ font-weight: 600; }}
QLabel#StirState[tone="missing"] {{ color: {p.danger}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {p.raised}; border: 1px solid {p.border}; border-radius: {RADIUS_SMALL}px; padding: 5px 8px; }}
QLineEdit {{ placeholder-text-color: {p.text_muted}; }}
QSpinBox::up-button, QSpinBox::down-button {{ background: transparent; border: none; width: 18px; }}
QSpinBox[compact="true"] {{ padding: 2px 6px; }}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {p.text_muted}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {p.ring}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{ color: {p.text_muted}; background: {p.surface}; border-color: {p.border_subtle}; }}
QAbstractItemView {{ background: {p.raised}; alternate-background-color: {p.surface}; }}
QHeaderView::section {{ background: {p.surface}; color: {p.text}; border: none; border-right: 1px solid {p.border}; padding: 4px 6px; }}
QFileDialog QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: {RADIUS_SMALL}px; padding: 3px; }}
QFileDialog QToolButton:hover, QFileDialog QToolButton:checked, QFileDialog QToolButton:pressed {{ background: {p.raised}; border-color: {p.border}; }}
QFileDialog QComboBox {{ combobox-popup: 0; }}
QAbstractItemView::item {{ background: transparent; color: {p.text}; selection-color: {p.on_accent}; }}
QAbstractItemView::item:selected {{ background: {p.accent}; color: {p.on_accent}; selection-color: {p.on_accent}; }}
QComboBox QAbstractItemView {{ background: {p.surface}; border: 1px solid {p.border}; outline: 0; }}
QComboBox QAbstractItemView::item {{ border: none; padding: 4px; }}

QSlider::groove:horizontal {{ height: 4px; background: {p.border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {p.ring}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {p.surface}; width: 12px; height: 12px; margin: -6px 0; border-radius: 8px; border: 2px solid {p.ring}; }}
QSlider::handle:horizontal:hover {{ background: {p.accent_subtle}; }}
QSlider::handle:horizontal:focus {{ background: {p.ring}; }}
QSlider::sub-page:horizontal:disabled {{ background: {p.border}; }}
QSlider::handle:horizontal:disabled {{ background: {p.surface}; border-color: {p.border}; }}

QCheckBox {{ spacing: 10px; background: transparent; }}
QCheckBox:focus {{ outline: 1px solid {p.ring}; outline-radius: 4px; }}
QCheckBox::indicator {{ width: 32px; height: 18px; border-radius: 10px; background: {p.raised}; border: 1px solid {p.border}; }}
QCheckBox::indicator:hover {{ border-color: {p.text_muted}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent}; }}
QCheckBox::indicator:disabled {{ background: {p.surface}; border-color: {p.border_subtle}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea#FlyoutScroll {{ border: 1px solid transparent; border-radius: {RADIUS + 1}px; }}
QScrollArea#FlyoutScroll:focus {{ border-color: {p.ring}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 3px; min-height: 28px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {p.border}; border-radius: 3px; min-width: 28px; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: {p.text_muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QPlainTextEdit {{ background: {p.raised}; border: 1px solid {p.border_subtle}; border-radius: {RADIUS_SMALL}px; padding: 8px; }}
QPlainTextEdit:focus {{ border-color: {p.ring}; }}
""".strip()
