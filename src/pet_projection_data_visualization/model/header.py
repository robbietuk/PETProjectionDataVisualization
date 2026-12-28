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


class HeaderMismatchError(OSError):
    """The header does not describe its data file."""


class CompressedDataError(HeaderMismatchError):
    """The data file is compressed, so its bytes are not the values that the header describes."""


class UnreadableDataFileError(HeaderMismatchError):
    """The header names no data file, or one that is missing, cannot be read or is on another computer. Also a file
    without a header that refers to others. ``short`` says so in one line."""

    def __init__(self, message: str, short: str) -> None:
        super().__init__(message)
        self.short = short


class PathTooLongError(OSError):
    """The path of the data file is longer than the library that reads it can handle."""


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
    # (actual - expected) / expected size of the data; None when the size could not be checked
    size_difference: float | None = 0.0
    integer_bytes: int | None = None  # bytes per value if the header says integers
    data_sets: int = 1  # in the file, such as time frames; only the first one is read
    # Lines that the library reading the file does not follow, so that its values are wrong:
    skipped_offset: int = 0  # the data offset in the header, if it was read from the start of the file instead
    scaling_factors: tuple[float, float] | None = None  # the one used for all of the data, and another in the header


def values_look_misread(values: npt.NDArray[np.float32], integer_bytes: int | None = None) -> bool:
    """Do ``values`` look like numbers read with the wrong type or byte order?

    Deliberately loose: True only for what no real data has, noisy or not. That is nearly every value
    being vanishingly small, or huge and vanishingly small values side by side. Zeros, NaN and infinity
    are ignored: empty bins and divisions by zero are normal. Other misreadings are not noticed.

    With ``integer_bytes`` the values were read as integers of that size, which are never huge or tiny. Then
    it is True when nearly all are multiples of 256 (2 bytes) or 65536 (4 bytes), as small counts are in the
    wrong byte order, or when nearly all 4-byte ones are where ordinary floats end up."""
    sample = values.reshape(-1)
    if sample.size > _SAMPLE:  # at random: regular steps could keep to a few columns
        sample = sample[np.random.default_rng(0).integers(0, sample.size, _SAMPLE)]
    sample = np.abs(sample)
    sample = sample[np.isfinite(sample) & (sample > 0)]
    if sample.size < _MIN_VALUES:
        return False
    if integer_bytes in (2, 4):
        if sample.min() == sample.max():  # one value says too little
            return False
        swapped = np.mean(sample % (256 if integer_bytes == 2 else 65536) == 0) > 0.99
        floats = integer_bytes == 4 and np.mean((sample > 5e8) & (sample < 2.2e9)) > 0.99
        return bool(swapped or floats)
    huge, tiny = float(np.mean(sample > HUGE)), float(np.mean(sample < TINY))
    return tiny > 0.99 or (huge > 0.05 and tiny > 0.05)
