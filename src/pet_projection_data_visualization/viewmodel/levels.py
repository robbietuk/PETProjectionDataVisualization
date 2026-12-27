# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: locked colour levels, the range of the whole data set to lock them at, and
which ranges of values can be colour levels."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from ..model import ProjDataset, Selection, finite_range

# How long the global range is read before the view gets a turn: short enough for a window that answers, long
# enough that repainting costs little next to it
GLOBAL_RANGE_TURN = 0.05  # seconds

# Of a level, in data units: the largest pixel value (about 3.4e38), and a little more because rounding and
# ``min_span`` can put the levels of such a pixel just above it
LARGEST_VALUE = float(np.finfo(np.float32).max) * (1 + 1e-4)


@dataclass(frozen=True)
class LevelLock:
    """Locked colour levels, kept in the display scale they were set in (``log`` = log(1 + x) display).

    Shown in the same scale they are returned exactly, so toggling the log display back and forth never
    drifts them; shown in the other scale they are mapped through the same transform as the pixel values
    (``x -> log(1 + max(x, 0))``, or its inverse ``expm1``), so they mark the same data values."""

    lo: float
    hi: float
    log: bool

    def shown(self, log_display: bool) -> tuple[float, float]:
        if log_display == self.log:
            return self.lo, self.hi
        if log_display:
            return float(np.log1p(max(self.lo, 0.0))), float(np.log1p(max(self.hi, 0.0)))
        return float(np.expm1(self.lo)), float(np.expm1(self.hi))


def min_span(value: float) -> float:
    """Smallest usable width of a level range starting at ``value`` (for constant data)."""
    if value == 0:
        return 1.0  # an empty slice
    return max(abs(value) * 1e-6, 1e-30)  # a narrower range overflows float32 when it is drawn


def has_range(data: npt.NDArray[np.float32]) -> bool:
    """Do the finite values in ``data`` differ?"""
    lo, hi = finite_range(data) or (0.0, 0.0)
    return lo < hi


class GlobalRangeReader:
    """Reads the range of the whole data set, as displayed in the TOF mode of ``sel``, a little at a time."""

    def __init__(self, dataset: ProjDataset, sel: Selection) -> None:
        self._dataset, self._sel = dataset, sel
        self._steps = dataset.global_range_steps(sel)
        self.progress = 0.0  # 0 to 1

    def advance(self, seconds: float) -> LevelLock | None:
        """Read on for about ``seconds``, and at least one step. Returns the lock at the range once it is known."""
        end = time.monotonic() + seconds
        for progress in self._steps:
            self.progress = progress
            if time.monotonic() >= end:
                return None
        lo, hi = self._dataset.global_range(self._sel)  # known by now
        if hi <= lo:
            hi = lo + min_span(lo)
        return LevelLock(float(lo), float(hi), False)  # data units; mapped if log display is on
