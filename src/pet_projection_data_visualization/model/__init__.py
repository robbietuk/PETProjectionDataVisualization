# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""MODEL layer: pure domain logic. Imports only the standard library and numpy: no Qt, no STIR,
no view-model code (enforced by tests/test_architecture.py)."""

from .dataset import ProjDataset
from .geometry import CYLINDRICAL_ONLY, NO_GEOMETRY, UNREADABLE_GEOMETRY, ScannerGeometry
from .header import CompressedDataError, HeaderGuess, HeaderMismatchError, HeaderReport, values_look_misread
from .info import ProjDataInfo, ProjDataSource
from .profiles import axis_profile, line_profile, sample_bilinear
from .selection import DIMENSIONS, Selection, SliceMode, TofMode
from .slices import SliceImage, SliceStats, compute_stats, finite_range
from .stir_setup import StirCheck, StirNotFoundError

__all__ = [
    "CYLINDRICAL_ONLY",
    "DIMENSIONS",
    "NO_GEOMETRY",
    "UNREADABLE_GEOMETRY",
    "CompressedDataError",
    "HeaderGuess",
    "HeaderMismatchError",
    "HeaderReport",
    "ProjDataInfo",
    "ProjDataSource",
    "ProjDataset",
    "ScannerGeometry",
    "Selection",
    "SliceImage",
    "SliceMode",
    "SliceStats",
    "StirCheck",
    "StirNotFoundError",
    "TofMode",
    "axis_profile",
    "compute_stats",
    "finite_range",
    "line_profile",
    "sample_bilinear",
    "values_look_misread",
]
