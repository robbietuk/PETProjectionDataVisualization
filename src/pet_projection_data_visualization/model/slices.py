# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""2D slices extracted from projection data, and their statistics."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import cast

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class SliceImage:
    """A 2D image plus what is needed to label axes and map pixels to bin indices."""

    data: npt.NDArray[np.float32]
    row_axis: str
    col_axis: str
    row_origin: int  # bin index of data[0, :]
    col_origin: int  # bin index of data[:, 0]

    @property
    def shape(self) -> tuple[int, int]:
        return cast(tuple[int, int], self.data.shape)  # always a 2D image

    def value_at(self, row: int, col: int) -> float | None:
        if 0 <= row < self.data.shape[0] and 0 <= col < self.data.shape[1]:
            return float(self.data[row, col])
        return None

    def indices_at(self, row: int, col: int) -> dict[str, int]:
        return {self.row_axis: self.row_origin + row, self.col_axis: self.col_origin + col}

    def pixel_from_axes(self, x: float, y: float) -> tuple[int, int]:
        """Map axis coordinates (x = column axis, y = row axis, in bin-index units, where an
        integer is a pixel *centre*) to ``(row, col)``. The result may lie outside the image."""
        return math.floor(y - self.row_origin + 0.5), math.floor(x - self.col_origin + 0.5)


@dataclass(frozen=True)
class SliceStats:
    minimum: float
    maximum: float
    mean: float
    std: float
    total: float
    nonzero_fraction: float  # of the finite values
    nonfinite: int = 0  # how many values are NaN or infinite, and so left out of all the others


def compute_stats(data: npt.ArrayLike) -> SliceStats:
    """Statistics over the *finite* values (NaN/inf are counted, but not propagated)."""
    d = np.asarray(data, dtype=np.float64)
    if d.size == 0:
        raise ValueError("cannot compute statistics of an empty slice")
    finite = d.reshape(-1)
    with np.errstate(invalid="ignore"):  # +inf and -inf together: the sum is NaN, which is all that is asked here
        total = float(finite.sum())
    if not math.isfinite(total):  # only then can a value be NaN or infinite: the search for them is half the work
        finite = finite[np.isfinite(finite)]
        if finite.size == 0:
            nan = float("nan")
            return SliceStats(nan, nan, nan, nan, 0.0, 0.0, d.size)
        total = float(finite.sum())
    # the mean and the standard deviation as numpy works them out, to the last digit, without summing again
    mean = total / finite.size
    squares = finite - mean
    np.multiply(squares, squares, out=squares)
    return SliceStats(
        float(finite.min()),
        float(finite.max()),
        mean,
        math.sqrt(float(squares.sum()) / finite.size),
        total,
        float(np.count_nonzero(finite)) / finite.size,
        d.size - finite.size,
    )


def finite_range(data: npt.ArrayLike) -> tuple[float, float] | None:
    """(min, max) over the finite values only, or None if there are none (NaN/inf are ignored)."""
    d = np.asarray(data)
    finite = d[np.isfinite(d)]
    if finite.size == 0:
        return None
    return float(finite.min()), float(finite.max())
