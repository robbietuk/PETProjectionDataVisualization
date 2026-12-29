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


def toolbar_axes(info: ProjDataInfo, sel: Selection) -> tuple[str, ...]:
    """The axes with a toolbar row, in order: segment, the fixed axis of the image type, then TOF."""
    return ("segment", sel.slice_mode.fixed_dimension) + (("tof",) if info.is_tof else ())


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
