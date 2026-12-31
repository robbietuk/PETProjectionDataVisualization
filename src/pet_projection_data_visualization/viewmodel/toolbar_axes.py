# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the axes of the slice toolbar (Qt-free, no state): which have a row, and which can play."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from ..model import ProjDataInfo, Selection, TofMode

DIM_LABELS = {
    "segment": "Segment",
    "axial": "Axial position",
    "view": "View",
    "tangential": "Tangential position",
    "tof": "TOF bin",
}
TOOLBAR_DIMENSIONS: Final = tuple(DIM_LABELS)  # every axis that can have a toolbar row, from top to bottom
DIM_NOUNS = {dim: label if label.startswith("TOF") else label.lower() for dim, label in DIM_LABELS.items()}


@dataclass(frozen=True)
class AxisRow:
    """One row of the slice toolbar: an axis that is not shown in the image (the segment, the fixed axis
    of the image type and, for TOF data, the TOF bin)."""

    name: str
    label: str
    lo: int
    hi: int
    value: int
    enabled: bool  # the value can be changed: more than one value and, for TOF, a single bin shown
    can_play: bool
    play_tip: str  # what the play button plays, or why it cannot
    playing: bool  # this axis is the one playing

    @property
    def can_step_back(self) -> bool:
        return self.enabled and self.value > self.lo

    @property
    def can_step_forward(self) -> bool:
        return self.enabled and self.value < self.hi


def toolbar_axes(info: ProjDataInfo, sel: Selection, collapse_tof: bool = False) -> tuple[str, ...]:
    """The axes with a toolbar row, in order: segment, the fixed axis of the image type, then TOF.
    TOF that is collapsed has none, as in non-TOF data."""
    return ("segment", sel.slice_mode.fixed_dimension) + (("tof",) if info.is_tof and not collapse_tof else ())


def play_blocker(info: ProjDataInfo, sel: Selection, dim: str) -> str | None:
    """Why ``dim`` cannot be played in ``sel``, or None if it can."""
    if dim not in toolbar_axes(info, sel):
        return f"{DIM_LABELS.get(dim, dim)} is an axis of the image"
    lo, hi = sel.range(info, dim)
    if hi <= lo:
        return f"Only one {DIM_NOUNS[dim]}: nothing to play"
    if dim == "tof" and sel.tof_mode is not TofMode.BIN:
        how = sel.tof_mode.name.capitalize()
        return f"The image shows the {how} over all TOF bins: choose Bin to play through the TOF bins"
    return None


def axis_rows(info: ProjDataInfo, sel: Selection, playing: str | None, collapse_tof: bool) -> tuple[AxisRow, ...]:
    """The rows of the toolbar while the axis ``playing`` plays (None: none does)."""
    rows: list[AxisRow] = []
    for dim in toolbar_axes(info, sel, collapse_tof):
        lo, hi = sel.range(info, dim)
        blocker = play_blocker(info, sel, dim)
        enabled = hi > lo and (dim != "tof" or sel.tof_mode is TofMode.BIN)
        tip = blocker if blocker is not None else f"Play through {DIM_NOUNS[dim]} {lo} to {hi}"
        rows.append(AxisRow(dim, DIM_LABELS[dim], lo, hi, sel.get(dim), enabled, blocker is None, tip, playing == dim))
    return tuple(rows)


def play_target(info: ProjDataInfo, sel: Selection, collapse_tof: bool, last: str | None) -> str:
    """The axis ``toggle_play`` plays: the one played ``last`` while it has a row, otherwise TOF if that has one; the
    fixed axis of the image type instead of a TOF row that cannot play."""
    axes = toolbar_axes(info, sel, collapse_tof)
    target = last if last is not None and last in axes else axes[-1]
    if target == "tof" and play_blocker(info, sel, target) is not None:
        return sel.active_dimension
    return target
