# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The numbers of a plot that the view draws itself: its ranges, its ticks and where its curves lie.

No Qt: the view (``view/own_plot.py``) only paints what these functions return. A plot is drawn straight from
its numbers in one paint, with no objects per axis, curve or tick that live from one picture to the next
(docs/UPDATE_SPEED.md, "Third round").
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Range = tuple[float, float]
Line = tuple[float, float, float, float]  # x0, y0, x1, y1 in the pixels of the widget
Curve = tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]  # x and y
NO_CURVE: Curve = (np.empty(0), np.empty(0))
_PIXELS_PER_NOTCH = 15  # a drag with the right button over this many pixels zooms as one notch of the wheel
ZOOM_PER_NOTCH = 1.02**-_PIXELS_PER_NOTCH  # one notch of the wheel, as pyqtgraph zooms
_MOST_NOTCHES = 200.0  # in one turn of the wheel; more would overflow a float
_LEAST_APART = 11  # pixels from one number beside an axis to the next: closer, they touch
_SMALLEST_SPAN = 1e-290  # of an axis; below it the steps between ticks are no numbers any more


@dataclass(frozen=True)
class Tick:
    value: float
    text: str  # empty for a small tick between the numbered ones


@dataclass(frozen=True)
class Axis:
    ticks: tuple[Tick, ...]
    scale: str  # such as "x1e+03" when the numbers at the ticks are thousands, else empty


@dataclass(frozen=True)
class Box:
    """Where the curves are drawn, in the pixels of the widget."""

    left: float
    top: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.left + self.width

    @property
    def bottom(self) -> float:
        return self.top + self.height


@dataclass(frozen=True)
class Label:
    """A number at a tick. ``x, y``: the middle of its top edge under an axis, the middle of its right edge
    beside one."""

    text: str
    x: float
    y: float


@dataclass(frozen=True)
class Marks:
    """What is drawn along one axis."""

    lines: tuple[Line, ...]  # the ticks
    labels: tuple[Label, ...]
    scale: str  # as in ``Axis``


def curve(x: Sequence[float], y: Sequence[float]) -> Curve:
    """``y`` over ``x`` as numbers to compute with. They must be equally many."""
    xs, ys = np.asarray(x, dtype=np.float64), np.asarray(y, dtype=np.float64)
    if xs.shape != ys.shape or xs.ndim != 1:
        raise ValueError(f"a curve needs as many x as y values, in one row each: {xs.shape} and {ys.shape}")
    return xs, ys


def padding_for(pixels: float) -> float:
    """The share of a range that is left free at each end: more in a small plot, as pyqtgraph does it."""
    return min(max(1.0 / math.sqrt(pixels), 0.02), 0.1) if pixels > 0 else 0.1


def fitted(lo: float, hi: float, pixels: float) -> Range:
    """A range that shows ``lo..hi`` with some room around it. One value gets a range of its own."""
    if not (math.isfinite(lo) and math.isfinite(hi)):
        return 0.0, 1.0
    if hi <= lo:
        room = abs(lo) * 0.5 if lo else 0.5
        return lo - room, lo + room
    room = (hi - lo) * padding_for(pixels)
    if not math.isfinite(room):  # the ends are too far apart for a float
        return lo, hi
    return lo - room, hi + room


def bounds(values: list[npt.NDArray[np.float64]]) -> Range | None:
    """The smallest and largest finite number of ``values``; None when there is none."""
    lo, hi = math.inf, -math.inf
    for one in values:
        if one.size == 0:
            continue
        low, high = float(np.min(one)), float(np.max(one))
        if not (math.isfinite(low) and math.isfinite(high)):
            finite = one[np.isfinite(one)]
            if finite.size == 0:
                continue
            low, high = float(finite.min()), float(finite.max())
        lo, hi = min(lo, low), max(hi, high)
    return (lo, hi) if lo <= hi else None


def held(view: Range, floor: float | None) -> Range:
    """``view``, moved up so that it does not reach below ``floor``."""
    if floor is None or view[0] >= floor:
        return view
    return floor, max(floor + (view[1] - view[0]), floor)


def zoomed(view: Range, about: float, notches: float, floor: float | None = None) -> Range:
    """``view`` after the wheel was turned by ``notches`` (positive: closer), around the value ``about``."""
    factor = ZOOM_PER_NOTCH ** min(max(notches, -_MOST_NOTCHES), _MOST_NOTCHES)
    lo, hi = about + (view[0] - about) * factor, about + (view[1] - about) * factor
    smallest = (
        max(abs(lo), abs(hi), abs(about), _SMALLEST_SPAN) * 1e-12
    )  # closer, and floats cannot tell the ticks apart
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi - lo <= smallest:
        return view
    return held((lo, hi), floor)


def drag_zoomed(view: Range, about: float, pixels: float, floor: float | None = None) -> Range:
    """``view`` after a drag with the right button over ``pixels`` (positive: closer), around the value ``about``:
    2 % for each pixel, as pyqtgraph zooms."""
    return zoomed(view, about, pixels / _PIXELS_PER_NOTCH, floor)


def panned(view: Range, by: float, floor: float | None = None) -> Range:
    """``view`` moved by ``by`` (in its own unit)."""
    return held((view[0] + by, view[1] + by), floor)


def _step(span: float, most: int) -> float:
    """The smallest of 1, 2, 5 times a power of ten that gives at most ``most`` steps over ``span``."""
    raw = span / max(most, 1)
    power = 10.0 ** math.floor(math.log10(raw))
    for nice in (1.0, 2.0, 5.0, 10.0):
        if raw <= nice * power * (1 + 1e-9):
            return nice * power
    return 10.0 * power


def axis(view: Range, pixels: float, per_label: float, whole: bool = False, plain: bool = False) -> Axis:
    """The ticks of an axis that shows ``view`` over ``pixels``, with a number about every ``per_label`` pixels
    and four small ticks between two numbers. Large and small numbers are shown as a few digits, with their
    common power of ten in ``scale``. ``whole``: the axis counts things, such as bins, so it has no ticks between
    whole numbers. ``plain``: an axis with no room for a scale writes each number in full, the long ones as
    ``1.5e+06``."""
    lo, hi = view
    span = hi - lo
    if not (span > _SMALLEST_SPAN and math.isfinite(span)) or pixels <= 0:
        return Axis((), "")
    step = _step(span, max(int(pixels // per_label), 1))
    if whole and step <= 1:
        numbers = range(math.ceil(lo), min(math.floor(hi), math.ceil(lo) + 400) + 1)
        return Axis(tuple(Tick(float(n), str(n)) for n in numbers), "")
    largest = max(abs(lo), abs(hi))
    power = 3 * math.floor(math.log10(largest) / 3) if (largest >= 1e4 or largest < 1e-2) and not plain else 0
    unit = 10.0**power
    decimals = max(0, -math.floor(math.log10(step / unit) + 1e-9))
    small = 1.0 if whole and step <= 5 else step / 5
    between = round(step / small)
    first = math.ceil(lo / small - 1e-9)
    count = math.floor(hi / small + 1e-9) - first + 1
    ticks: list[Tick] = []
    for n in range(first, first + min(count, 400)):
        value = n * small
        text = (_in_full(value, decimals) if plain else f"{value / unit:.{decimals}f}") if n % between == 0 else ""
        ticks.append(Tick(value, "0" if text and float(text) == 0 else text))
    return Axis(tuple(ticks), f"x1e{power:+03d}" if power else "")


def upright_axis(view: Range, pixels: float, per_label: float, plain: bool = False) -> Axis:
    """``axis`` beside a plot. One number gives no scale, so in a low plot two or more stand closer together than
    ``per_label``, unless they would touch."""
    shown = axis(view, pixels, per_label, plain=plain)
    if len(_numbered(shown)) >= 2:
        return shown
    for steps in range(2, int(max(pixels, 0) // _LEAST_APART) + 3):  # more would touch
        finer = axis(view, pixels, pixels / (steps + 0.5), plain=plain)
        if len(values := _numbered(finer)) >= 2:
            apart = (values[1] - values[0]) / (view[1] - view[0]) * pixels
            return finer if apart >= _LEAST_APART else shown
    return shown


def _numbered(shown: Axis) -> list[float]:
    return [tick.value for tick in shown.ticks if tick.text]


def _in_full(value: float, decimals: int) -> str:
    return f"{value:g}" if abs(value) >= 1e4 or 0 < abs(value) < 1e-3 else f"{value:.{min(decimals, 10)}f}"


def segments(
    x: npt.NDArray[np.float64], y: npt.NDArray[np.float64], across: Range, up: Range, box: Box
) -> npt.NDArray[np.float64]:
    """The lines that join the points ``(x, y)``, one row ``x0, y0, x1, y1`` in pixels each. A line to or from
    a value that is not a number is left out, so the curve has a gap there."""
    px, py = pixels_of(x, y, across, up, box)
    if px.size < 2:
        return np.empty((0, 4))
    lines = np.empty((px.size - 1, 4))
    lines[:, 0], lines[:, 1], lines[:, 2], lines[:, 3] = px[:-1], py[:-1], px[1:], py[1:]
    whole = np.isfinite(lines).all(axis=1)
    return lines if whole.all() else lines[whole]


def pixels_of(
    x: npt.NDArray[np.float64], y: npt.NDArray[np.float64], across: Range, up: Range, box: Box
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """Where the points ``(x, y)`` lie in the widget: y grows upwards in the plot and downwards on the screen."""
    sx = box.width / ((across[1] - across[0]) or 1.0)
    sy = box.height / ((up[1] - up[0]) or 1.0)
    with np.errstate(invalid="ignore", over="ignore"):  # values near the largest float: no place, so not drawn
        return box.left + (x - across[0]) * sx, box.top + box.height - (y - up[0]) * sy


def pixel_of(value: float, view: Range, start: float, length: float, upwards: bool = False) -> float:
    """Where ``value`` lies along an axis that shows ``view`` from pixel ``start`` over ``length`` pixels."""
    span = view[1] - view[0]
    share = (value - view[0]) / span if span else 0.5
    return start + length * (1 - share) if upwards else start + length * share


def value_at(pixel: float, view: Range, start: float, length: float, upwards: bool = False) -> float:
    """The opposite of ``pixel_of``."""
    share = (pixel - start) / length if length else 0.0
    return view[0] + (view[1] - view[0]) * ((1 - share) if upwards else share)


def place(x: float, y: float, across: Range, up: Range, box: Box) -> tuple[float, float]:
    """Where the value ``(x, y)`` is drawn in the widget."""
    return pixel_of(x, across, box.left, box.width), pixel_of(y, up, box.top, box.height, upwards=True)


def value_under(px: float, py: float, across: Range, up: Range, box: Box) -> tuple[float, float]:
    """The opposite of ``place``."""
    return value_at(px, across, box.left, box.width), value_at(py, up, box.top, box.height, upwards=True)


def following(curves: Sequence[npt.NDArray[np.float64]], pixels: float, also: float | None = None) -> Range | None:
    """The range that shows all of ``curves``, and the value ``also``, over ``pixels``. None: nothing to show."""
    values = [*curves, np.array([also])] if also is not None else list(curves)
    ends = bounds(values)
    return None if ends is None else fitted(*ends, pixels)


def dragged(view: Range, pixels: float, length: float, floor: float | None = None) -> Range:
    """``view`` after a drag that moves what it shows by ``pixels`` towards its upper end, over an axis of
    ``length`` pixels."""
    return panned(view, -pixels * (view[1] - view[0]) / length if length else 0.0, floor)


def frame_lines(box: Box) -> tuple[Line, Line]:
    """The left and the bottom edge of ``box``, where the axes are."""
    return (box.left, box.top, box.left, box.bottom), (box.left, box.bottom, box.right, box.bottom)


def upright(value: float, across: Range, box: Box) -> Line:
    """A line over the whole height of ``box`` at ``value`` on the horizontal axis."""
    x = pixel_of(value, across, box.left, box.width)
    return x, box.top, x, box.bottom


def level(value: float, up: Range, box: Box) -> Line:
    """A line over the whole width of ``box`` at ``value`` on the vertical axis."""
    y = pixel_of(value, up, box.top, box.height, upwards=True)
    return box.left, y, box.right, y


def bottom_marks(
    view: Range, box: Box, per_label: float, long: float, short: float, gap: float, whole: bool = False
) -> Marks:
    """Ticks below ``box``, ``long`` pixels at a number and ``short`` between, with the numbers ``gap`` under
    them. Ticks lie on whole pixels, so they are sharp."""
    shown = axis(view, box.width, per_label, whole)
    base = round(box.bottom)
    lines: list[Line] = []
    labels: list[Label] = []
    for tick in shown.ticks:
        x = round(pixel_of(tick.value, view, box.left, box.width))
        lines.append((x, base, x, base + (long if tick.text else short)))
        if tick.text:
            labels.append(Label(tick.text, x, base + long + gap))
    return Marks(tuple(lines), tuple(labels), shown.scale)


def left_marks(
    view: Range, box: Box, per_label: float, long: float, short: float, gap: float, plain: bool = False
) -> Marks:
    """As ``bottom_marks``, to the left of ``box``."""
    shown = upright_axis(view, box.height, per_label, plain)
    edge = round(box.left)
    lines: list[Line] = []
    labels: list[Label] = []
    for tick in shown.ticks:
        y = round(pixel_of(tick.value, view, box.top, box.height, upwards=True))
        lines.append((edge - (long if tick.text else short), y, edge, y))
        if tick.text:
            labels.append(Label(tick.text, edge - long - gap, y))
    return Marks(tuple(lines), tuple(labels), shown.scale)


def numbers(view: Range, pixels: float, per_label: float, plain: bool = False) -> tuple[str, ...]:
    """The numbers at the ticks of ``upright_axis(view, pixels, per_label)``: the margin beside an upright axis must have
    room for the widest of them, which the font decides and not the count of its digits."""
    return tuple(tick.text for tick in upright_axis(view, pixels, per_label, plain).ticks if tick.text)


def zoomed_at(
    across: Range, up: Range, px: float, py: float, notches: float, box: Box, floor: float | None = None
) -> tuple[Range | None, Range | None]:
    """The ranges after the wheel was turned at the pixel ``(px, py)``; None for one that the wheel leaves alone.
    Beside the upright axis only that axis zooms, under the level one only that one, as a user who points at an
    axis means. The other one goes on as it was: following the curve, if it did."""
    x, y = value_under(px, py, across, up, box)
    return (
        None if px < box.left else zoomed(across, x, notches),
        None if py > box.bottom else zoomed(up, y, notches, floor),
    )


def name_place(box: Box, text_width: float, widget_height: float) -> tuple[float, float]:
    """Where the name of the left axis starts, counted down from the top of the widget, and how long its room is.
    It is centred on the axis. In a plot too low for it, it reaches past both ends of the axis, as far as the
    widget goes, so that it is whole there too."""
    room = max(box.height, min(text_width + 2.0, widget_height))
    return min(max(box.bottom + (room - box.height) / 2, room), widget_height), room  # cut at neither end


def drag_zoomed_at(
    across: Range, up: Range, px: float, py: float, right: float, upwards: float, box: Box, floor: float | None = None
) -> tuple[Range | None, Range | None]:
    """The ranges after a drag with the right button that began at the pixel ``(px, py)`` and went ``right`` and
    ``upwards`` pixels; None for one that the drag leaves alone, as in ``zoomed_at``."""
    x, y = value_under(px, py, across, up, box)
    return (
        None if px < box.left else drag_zoomed(across, x, right),
        None if py > box.bottom else drag_zoomed(up, y, upwards, floor),
    )
