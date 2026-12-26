# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""What can be told about a data file from its text header, and values that no header should give."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

# Real projection data, however noisy, scaled or corrected, stays far inside these limits. Numbers read with
# the wrong type or byte order mostly do not: their exponent bits come from something else.
HUGE = 1e25
TINY = 1e-25
_SAMPLE = 1_000_000  # values looked at
_MIN_VALUES = 20  # fewer non-zero values say nothing


@dataclass(frozen=True)
class HeaderGuess:
    """A header line that is missing (``found`` is empty) or not understood, and what is used instead."""

    keyword: str
    assumed: str
    found: str = ""


@dataclass(frozen=True)
class HeaderReport:
    """How well the header of a file describes its data file."""

    guesses: tuple[HeaderGuess, ...] = ()
    # (actual - expected) / expected size of the data; 0 when they agree or the size was not checked
    size_difference: float = 0.0
    too_long: bool = False  # so much longer that the header may be wrong


def values_look_misread(values: npt.NDArray[np.float32]) -> bool:
    """Do ``values`` look like numbers read with the wrong type or byte order?

    Deliberately loose: True only for what no real data has, noisy or not. That is nearly every value
    being vanishingly small, or huge and vanishingly small values side by side. Zeros, NaN and infinity
    are ignored: empty bins and divisions by zero are normal. Other misreadings are not noticed."""
    step = max(1, values.size // _SAMPLE) | 1  # odd, so it does not keep to a few columns of an even width
    sample = np.abs(values.reshape(-1)[::step])
    sample = sample[np.isfinite(sample) & (sample > 0)]
    if sample.size < _MIN_VALUES:
        return False
    huge, tiny = float(np.mean(sample > HUGE)), float(np.mean(sample < TINY))
    return tiny > 0.99 or (huge > 0.05 and tiny > 0.05)
