# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: what the profile plots of a pane show (Qt-free, no state).

* The **TOF profile** is the counts in every TOF bin of one LOR. With a single bin shown the plot marks
  that bin; with TOF collapsed (Sum, Mean or Max) it is shown as context, and the collapsed value the
  image shows is drawn as a reference line.
* The **line profile** reads the image as displayed (a single TOF bin, or Sum/Mean/Max), in data units:
  ``ROW`` and ``COLUMN`` take the exact bins of the image row or column through a pixel, ``FREE`` samples
  a line drawn anywhere on the image (interpolated, against the distance in bins). For TOF data it can
  add one curve per TOF bin along the same line (``overlay``), and says where its line lies on the image
  (``path``), so the view can draw it there.

An LOR is a dict with the ``segment``, ``view``, ``axial`` and ``tangential`` bin numbers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

import numpy as np
import numpy.typing as npt

from ..model import ProjDataset, Selection, SliceImage, TofMode, axis_profile, line_profile
from . import formatting

Lor = dict[str, int]
FreeLine = tuple[float, float, float, float]  # x0, y0, x1, y1 in axis coordinates of the image
REFERENCE_ROOM = 3.0  # the TOF plot shows its reference line up to this many times the highest bin
LOR_AXES = ("segment", "view", "axial", "tangential")
TOF_PROFILE_ERROR = "TOF profile unavailable"  # how the message about one that cannot be read starts
FREE_LINE_INSET = 0.15  # the default free line runs corner to corner, this fraction in from the edges


class LineMode(Enum):
    ROW = "Row"  # along the image's column axis, through the pixel's row
    COLUMN = "Column"  # along the image's row axis, through the pixel's column
    FREE = "Free"  # along a line drawn on the image


@dataclass(frozen=True)
class TofProfile:
    x: tuple[int, ...]
    y: tuple[float, ...]
    title: str
    context: str = ""  # set while TOF is collapsed: what the plot shows next to the image
    reference: float | None = None  # the collapsed value (Sum, Mean or Max) of this LOR, if a plot can show it

    @property
    def reference_fits(self) -> bool:
        """Whether a plot of the bins still shows them when it has room for ``reference`` too: the Sum of many
        bins is far above each of them, and would flatten the profile."""
        if self.reference is None:
            return False
        peak = max((abs(v) for v in self.y if math.isfinite(v)), default=0.0)
        return abs(self.reference) <= REFERENCE_ROOM * peak

    @property
    def floor(self) -> float | None:
        """What a plot of the bins need not show anything below: 0 when every count is >= 0, else None."""
        return 0.0 if self.y and all(count >= 0 for count in self.y) else None


@dataclass(frozen=True)
class LineProfile:
    x: tuple[float, ...]
    y: tuple[float, ...]  # NaN where a free line leaves the image
    x_label: str
    title: str
    overlay: tuple[tuple[float, ...], ...] = ()  # one curve per TOF bin, at the same x
    overlay_bins: tuple[int, ...] = ()
    path: FreeLine | None = None  # where the line lies on the image (x0, y0, x1, y1), for drawing it there


def lor_at(sel: Selection, image: SliceImage, row: int, col: int) -> Lor:
    """The LOR of pixel ``(row, col)`` of ``image``, the current slice of ``sel``."""
    lor = {d: sel.get(d) for d in LOR_AXES}
    lor.update(image.indices_at(row, col))
    return lor


def image_position(image: SliceImage, lor: Lor) -> tuple[float, float]:
    """Where ``lor`` lies on ``image`` in axis coordinates ``(x, y)``: its bins on the column and row axes."""
    return float(lor[image.col_axis]), float(lor[image.row_axis])


def pixel_of(image: SliceImage, lor: Lor) -> tuple[int, int] | None:
    """``(row, col)`` of ``lor`` on ``image``, or None if it lies outside it."""
    row, col = lor[image.row_axis] - image.row_origin, lor[image.col_axis] - image.col_origin
    rows, cols = image.shape
    return (row, col) if 0 <= row < rows and 0 <= col < cols else None


def other_slice(lor: Lor, sel: Selection) -> str:
    """What the caption of a profile of ``sel`` adds while the profiles are frozen at ``lor`` of another slice,
    e.g. " of axial 21 (frozen: axial 11)"; "" while the LOR is in this slice."""
    axes = [axis for axis in ("segment", sel.slice_mode.fixed_dimension) if lor[axis] != sel.get(axis)]
    if not axes:
        return ""
    shown, frozen = (", ".join(f"{a} {value(a)}" for a in axes) for value in (sel.get, lor.__getitem__))
    return f" of {shown} (frozen: {frozen})"


def line_axis_names(image: SliceImage) -> tuple[str, str]:
    """What ``ROW`` and ``COLUMN`` read on ``image``, e.g. ("along tangential", "along view") on a sinogram."""
    return f"along {image.col_axis}", f"along {image.row_axis}"


def default_free_line(image: SliceImage) -> FreeLine:
    """A free line across ``image`` from near its top-left corner to near its bottom-right one."""
    rows, cols = image.shape
    x0, y0 = image.col_origin - 0.5, image.row_origin - 0.5
    dx, dy = FREE_LINE_INSET * cols, FREE_LINE_INSET * rows
    return x0 + dx, y0 + dy, x0 + cols - dx, y0 + rows - dy


def fit_free_line(line: FreeLine, image: SliceImage) -> FreeLine:
    """The part of ``line`` inside ``image`` (the same direction), or the default line if there is next to none."""
    rows, cols = image.shape
    x0, y0, x1, y1 = line
    dx, dy = x1 - x0, y1 - y0
    start, end = 0.0, 1.0  # the part inside, as fractions of the line
    for origin, delta, lo, size in ((x0, dx, image.col_origin - 0.5, cols), (y0, dy, image.row_origin - 0.5, rows)):
        if delta == 0:
            if not lo <= origin <= lo + size:
                return default_free_line(image)
            continue
        a, b = sorted(((lo - origin) / delta, (lo + size - origin) / delta))
        start, end = max(start, a), min(end, b)
    if start <= 0 and end >= 1:
        return line
    if (end - start) * math.hypot(dx, dy) < 1:  # under one bin: the two handles would lie on each other
        return default_free_line(image)
    return x0 + start * dx, y0 + start * dy, x0 + end * dx, y0 + end * dy


def keep_free_line_inside(line: FreeLine, previous: FreeLine, image: SliceImage) -> FreeLine:
    """``line``, dragged from ``previous``, kept inside ``image`` so that its handles stay within reach.
    A line dragged as a whole keeps its length and stops at the edge; a handle alone stops at the edge."""
    rows, cols = image.shape
    ends: list[tuple[float, float]] = []  # (start, end) along x, then along y
    moved = [new - old for new, old in zip(line, previous, strict=True)]
    whole = math.isclose(moved[0], moved[2], abs_tol=1e-6) and math.isclose(moved[1], moved[3], abs_tol=1e-6)
    for a, b, lo, size in (
        (line[0], line[2], image.col_origin - 0.5, cols),
        (line[1], line[3], image.row_origin - 0.5, rows),
    ):
        hi = lo + size
        if whole and abs(b - a) <= size:
            shift = max(lo - min(a, b), 0.0) + min(hi - max(a, b), 0.0)
            a, b = a + shift, b + shift
        ends.append((min(max(a, lo), hi), min(max(b, lo), hi)))
    (x0, x1), (y0, y1) = ends
    return x0, y0, x1, y1


@dataclass(frozen=True)
class DrawnLine:
    """The free profile line as the user drew it, and the row and column axis of the image it was drawn on."""

    line: FreeLine
    axes: tuple[str, str]


class FreeLineMemory:
    """Keeps the free line as drawn, and says where it is on the image shown. It starts across the image, and again
    when the image axes change (a line drawn on a sinogram means nothing on a viewgram). On a smaller image (a segment
    with fewer axial positions) it is cut to the part inside, within reach; a larger one gives it back."""

    def __init__(self, drawn: DrawnLine | None = None) -> None:
        self.drawn = drawn  # before a smaller image cut it
        self._extent: tuple[int, int, int, int] | None = None  # the image extent it was fitted to

    def on(self, image: SliceImage, shown: FreeLine | None) -> FreeLine:
        """The line on ``image``; ``shown`` is the one on screen now, None if there is none."""
        axes, extent = (image.row_axis, image.col_axis), (*image.shape, image.row_origin, image.col_origin)
        if self.drawn is None or self.drawn.axes != axes:
            shown = default_free_line(image)
            self.drawn = DrawnLine(shown, axes)
        elif shown is None or extent != self._extent:
            shown = fit_free_line(self.drawn.line, image)
        self._extent = extent
        return shown

    def drag(self, line: FreeLine, shown: FreeLine, image: SliceImage) -> FreeLine:
        """The user dragged the line from ``shown`` to ``line``: where it is now, inside ``image``."""
        inside = keep_free_line_inside(line, shown, image)
        self.drawn = DrawnLine(inside, (image.row_axis, image.col_axis))
        return inside


def row_or_column_path(image: SliceImage, mode: LineMode, lor: Lor) -> FreeLine:
    """Where the ``ROW`` or ``COLUMN`` profile through ``lor`` lies on ``image``: a line through the centre of
    its pixels, from one edge of the image to the other (axis coordinates, like ``FreeLine``)."""
    rows, cols = image.shape
    if mode is LineMode.ROW:
        y = float(lor[image.row_axis])
        return image.col_origin - 0.5, y, image.col_origin + cols - 0.5, y
    x = float(lor[image.col_axis])
    return x, image.row_origin - 0.5, x, image.row_origin + rows - 0.5


def collapsed_value(values: npt.NDArray[np.float64], mode: TofMode) -> float | None:
    """What the image shows for an LOR whose TOF bins hold ``values``, when TOF is collapsed by ``mode``."""
    if mode is TofMode.SUM:
        return float(values.sum())
    if mode is TofMode.MEAN:
        return float(values.mean())
    if mode is TofMode.MAX:
        return float(values.max())
    return None


def tof_profile(dataset: ProjDataset, sel: Selection, lor: Lor) -> TofProfile:
    """The counts in every TOF bin of ``lor`` (raises if it cannot be read). While ``sel`` collapses TOF it
    says so (``context``) and gives the collapsed value the image shows (``reference``, unless that is not finite)."""
    values = dataset.tof_profile(lor["segment"], lor["view"], lor["axial"], lor["tangential"], sel.slice_mode)
    title = formatting.format_profile_title(
        lor["segment"], lor["view"], lor["axial"], lor["tangential"], float(values.sum())
    )
    reference = collapsed_value(values, sel.tof_mode)
    context = ""
    if reference is not None:
        how = sel.tof_mode.name.capitalize()
        fixed = ("segment", sel.slice_mode.fixed_dimension)
        if all(lor[axis] == sel.get(axis) for axis in fixed):
            context = f"TOF bins at this LOR (the image shows their {how}: {formatting.format_count(reference)})"
        else:  # frozen, and the image has moved on to another slice
            context = f"TOF bins at the frozen LOR, which is on another slice (their {how}: {formatting.format_count(reference)})"
    if reference is not None and not math.isfinite(reference):
        reference = None  # there is no place for NaN or infinity in a plot
    return TofProfile(tuple(dataset.info.tof_bins), tuple(float(v) for v in values), title, context, reference)


def line_profile_for(
    dataset: ProjDataset,
    image: SliceImage,
    mode: LineMode,
    lor: Lor | None,
    free_line: FreeLine | None,
    bin_images: tuple[SliceImage, ...] = (),
) -> LineProfile | None:
    """The line profile of ``image`` (the current slice): ``ROW``/``COLUMN`` through ``lor``
    (None if there is no LOR or it lies outside the image), ``FREE`` along ``free_line``. ``bin_images``
    (``image`` in every TOF bin, or none) add one curve per TOF bin along the same line."""

    def read(img: SliceImage) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
        if mode is LineMode.FREE:
            assert free_line is not None
            x0, y0, x1, y1 = free_line
            return line_profile(img, (x0, y0), (x1, y1))
        assert pixel is not None
        along = img.col_axis if mode is LineMode.ROW else img.row_axis
        return axis_profile(img, along, *pixel)

    pixel: tuple[int, int] | None = None
    if mode is LineMode.FREE:
        if free_line is None:
            return None
        x_label = "distance (bins)"
        x0, y0, x1, y1 = free_line
        title = f"({image.col_axis}, {image.row_axis}) from ({x0:.1f}, {y0:.1f}) to ({x1:.1f}, {y1:.1f})"
        path = free_line
    else:
        if lor is None or (pixel := pixel_of(image, lor)) is None:
            return None
        if mode is LineMode.ROW:
            x_label, fixed = image.col_axis, image.row_axis
        else:
            x_label, fixed = image.row_axis, image.col_axis
        title = f"along {x_label} at {fixed} {lor[fixed]}"
        path = row_or_column_path(image, mode, lor)
    x, y = read(image)
    curves: list[tuple[float, ...]] = []
    bins: tuple[int, ...] = ()
    if bin_images:
        bins = tuple(dataset.info.tof_bins)
        for bin_image in bin_images:
            _, values = read(bin_image)
            curves.append(tuple(float(v) for v in values))
    return LineProfile(
        tuple(float(v) for v in x), tuple(float(v) for v in y), x_label, title, tuple(curves), bins, path
    )
