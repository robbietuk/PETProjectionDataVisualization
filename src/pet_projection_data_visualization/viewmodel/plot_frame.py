# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The numbers of a plot that the view draws itself: its ranges, its ticks and where its curves lie.

No Qt: the view (``view/own_plot.py``) only paints what these functions return. A plot is drawn straight from
its numbers in one paint, with no objects per axis, curve or tick that live from one picture to the next
(docs/UPDATE_SPEED.md, "Third round").
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

Range = tuple[float, float]
ZOOM_PER_NOTCH = 1.02**-15  # one notch of the wheel, as pyqtgraph zooms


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
    factor = ZOOM_PER_NOTCH**notches
    lo, hi = about + (view[0] - about) * factor, about + (view[1] - about) * factor
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi - lo <= abs(about) * 1e-12:
        return view
    return held((lo, hi), floor)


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


def axis(view: Range, pixels: float, per_label: float) -> Axis:
    """The ticks of an axis that shows ``view`` over ``pixels``, with a number about every ``per_label`` pixels
    and four small ticks between two numbers. Large and small numbers are shown as a few digits, with their
    common power of ten in ``scale``."""
    lo, hi = view
    span = hi - lo
    if not (span > 0 and math.isfinite(span)) or pixels <= 0:
        return Axis((), "")
    step = _step(span, max(int(pixels // per_label), 1))
    largest = max(abs(lo), abs(hi))
    power = 3 * math.floor(math.log10(largest) / 3) if largest >= 1e4 or largest < 1e-2 else 0
    unit = 10.0**power
    decimals = max(0, -math.floor(math.log10(step / unit) + 1e-9))
    small = step / 5
    first = math.ceil(lo / small - 1e-9)
    count = math.floor(hi / small + 1e-9) - first + 1
    ticks = []
    for n in range(first, first + min(count, 400)):
        value = n * small
        text = f"{value / unit:.{decimals}f}" if n % 5 == 0 else ""
        ticks.append(Tick(value, "0" if text and float(text) == 0 else text))
    return Axis(tuple(ticks), f"x1e{power:+03d}" if power else "")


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
    sx = box.width / (across[1] - across[0])
    sy = box.height / (up[1] - up[0])
    return box.left + (x - across[0]) * sx, box.top + box.height - (y - up[0]) * sy


def pixel_of(value: float, view: Range, start: float, length: float, upwards: bool = False) -> float:
    """Where ``value`` lies along an axis that shows ``view`` from pixel ``start`` over ``length`` pixels."""
    share = (value - view[0]) / (view[1] - view[0])
    return start + length * (1 - share) if upwards else start + length * share


def value_at(pixel: float, view: Range, start: float, length: float, upwards: bool = False) -> float:
    """The opposite of ``pixel_of``."""
    share = (pixel - start) / length if length else 0.0
    return view[0] + (view[1] - view[0]) * ((1 - share) if upwards else share)
