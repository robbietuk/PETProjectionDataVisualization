# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The numbers of the colour bar that the view draws itself: the histogram of the slice, where it and the two
level handles lie, and what a press of the mouse takes hold of.

No Qt: the view (``view/colour_bar.py``) only paints what these functions return, as ``plot_frame`` does it for
the profile plots (docs/UPDATE_SPEED.md, "Fourth round").
"""

from __future__ import annotations

import math
from typing import Literal

import numpy as np
import numpy.typing as npt

from .plot_frame import Box, Range, drag_zoomed, fitted, pixel_of, value_at, zoomed

BINS = 499  # as pyqtgraph drew it: 500 edges from the smallest to the largest value
_MOST_PER_AXIS = 200  # values looked at along each axis of the slice; a larger slice is read in steps
Histogram = tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]  # levels, and the share of the fullest bin
Grip = Literal["low", "high", "both"]
Table = npt.NDArray[np.uint8]  # one row of red, green, blue for each colour


def level_histogram(
    image: npt.NDArray[np.floating] | npt.NDArray[np.integer],
) -> Histogram | None:
    """``BINS`` levels from the smallest to the largest value, and for each the share of the fullest bin's count:
    the values are counted in ``BINS`` equal ranges, and the first and the last are drawn at the two ends, so that
    the histogram reaches exactly as far as the data. Values that are no numbers are left out; None when no
    number is left, or when ``image`` is empty."""
    if image.ndim != 2 or image.size == 0:
        return None
    rows, columns = image.shape
    looked_at = image[:: max(1, math.ceil(rows / _MOST_PER_AXIS)), :: max(1, math.ceil(columns / _MOST_PER_AXIS))]
    lowest, highest = float(looked_at.min()), float(looked_at.max())
    if not (math.isfinite(lowest) and math.isfinite(highest)):
        looked_at = looked_at[np.isfinite(looked_at)]
        if looked_at.size == 0:
            return None
        lowest, highest = float(looked_at.min()), float(looked_at.max())
    if highest - lowest < 4 * BINS * math.ulp(max(abs(lowest), abs(highest))):
        # one value, or values too close to count between them: a range of its own, also for a value so large
        # that adding 1 does not change it
        highest = lowest + max(1.0, abs(lowest) * 1e-6)
    if not math.isfinite(highest - lowest):
        return None  # the ends are too far apart to count between them
    # as 64-bit numbers: the ends of a 32-bit type are too far apart for numpy to count in that type
    counts, _ = np.histogram(looked_at.astype(np.float64, copy=False), bins=BINS, range=(lowest, highest))
    levels = np.linspace(lowest, highest, BINS)
    return levels, counts / max(int(counts.max()), 1)


def shown_range(histogram: Histogram | None, levels: Range, pixels: float) -> Range:
    """The axis that shows all of the histogram and both levels, with some room around them."""
    lo, hi = levels
    if histogram is not None and histogram[0].size:
        lo, hi = min(lo, float(histogram[0][0])), max(hi, float(histogram[0][-1]))
    return fitted(lo, hi, pixels)


def outline(histogram: Histogram, view: Range, box: Box) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """The corners of the filled shape of ``histogram`` in ``box``: levels upwards, counts to the right from the
    left edge. It starts and ends on that edge, so it can be filled."""
    levels, shares = histogram
    span = (view[1] - view[0]) or 1.0
    with np.errstate(over="ignore", invalid="ignore"):
        py = box.top + box.height * (1 - (levels - view[0]) / span)
    px = box.left + shares * box.width
    if not (math.isfinite(span) and np.isfinite(py).all() and py.size):
        return np.empty(0), np.empty(0)
    return np.concatenate(([box.left], px, [box.left])), np.concatenate(([py[0]], py, [py[-1]]))


def level_places(levels: Range, view: Range, box: Box) -> tuple[float, float]:
    """The pixel rows of the low and the high level."""
    return (
        pixel_of(levels[0], view, box.top, box.height, upwards=True),
        pixel_of(levels[1], view, box.top, box.height, upwards=True),
    )


def grip(py: float, levels: Range, view: Range, box: Box, reach: float) -> Grip | None:
    """What a press at pixel row ``py`` takes hold of: a level within ``reach`` pixels (the nearer one), both
    when it is between them, nothing outside."""
    low, high = level_places(levels, view, box)
    to_low, to_high = abs(py - low), abs(py - high)
    if min(to_low, to_high) <= reach:
        return "high" if to_high <= to_low else "low"
    return "both" if high < py < low else None


def moved_levels(held: Grip, levels: Range, by: float) -> Range:
    """``levels`` after what is ``held`` moved by ``by`` (in the unit of the levels). One level stops at the
    other: they never change places."""
    lo, hi = levels
    if held == "both":
        return lo + by, hi + by
    if held == "low":
        return min(lo + by, hi), hi
    return lo, max(hi + by, lo)


def padded(lo: float, hi: float, padding: float) -> Range:
    """``lo..hi`` with the share ``padding`` of its length added at each end."""
    room = (hi - lo) * padding
    return lo - room, hi + room


def level_change(pixels: float, view: Range, box: Box) -> float:
    """How far a level moves when the mouse moves ``pixels`` down the screen."""
    return -pixels * (view[1] - view[0]) / box.height if box.height else 0.0


def zoomed_about(view: Range, py: float, notches: float, box: Box) -> Range:
    """``view`` after the wheel was turned by ``notches`` at the pixel row ``py``."""
    return zoomed(view, value_at(py, view, box.top, box.height, upwards=True), notches)


def zoomed_by_drag(view: Range, py: float, pixels_up: float, box: Box) -> Range:
    """``view`` after a drag with the right button that began at the pixel row ``py`` and went ``pixels_up``:
    up is closer, and the level that was pressed stays under the place of the press."""
    return drag_zoomed(view, value_at(py, view, box.top, box.height, upwards=True), pixels_up)


def room_for(widths: list[float], now: float, slack: float) -> float:
    """The room for the numbers of the axis, in whole pixels: it grows at once and gets narrower only when
    ``slack`` pixels are spare, so that the image beside it does not move with every other slice."""
    need = float(math.ceil(max(widths, default=0.0)))
    return need if need > now or need < now - slack else now


def strip(table: Table) -> bytes:
    """The colours of ``table`` as the bytes of a picture one pixel wide, the last colour at the top."""
    return np.ascontiguousarray(table[::-1, :3]).tobytes()


def histogram_box(numbers: float, tick: float, top: float, width: float, height: float) -> Box:
    """Where the histogram is drawn in a bar of ``height`` pixels: right of the ``numbers`` and their ``tick``,
    with ``top`` pixels free above and below."""
    return Box(numbers + tick, top, width, max(height - 2 * top, 1.0))


def strip_left(box: Box, link: float) -> float:
    """The left edge of the strip of colours, ``link`` pixels right of the histogram in ``box``."""
    return box.right + link


def level_place(level: float, view: Range, box: Box) -> tuple[float, float]:
    """The middle of the histogram at ``level``, in pixels."""
    return box.left + box.width / 2, pixel_of(level, view, box.top, box.height, upwards=True)
