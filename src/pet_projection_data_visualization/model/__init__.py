# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""MODEL layer: pure domain logic. Imports only the standard library and numpy: no Qt, no STIR,
no view-model code (enforced by tests/test_architecture.py)."""

from .dataset import ProjDataset
from .file_types import ARRAY_FILE_TYPES, FILE_TYPES, INTERFILE, NUMPY_ARCHIVE, NUMPY_ARRAY
from .geometry import GeometryNote, ScannerGeometry
from .header import (
    CompressedDataError,
    HeaderGuess,
    HeaderMismatchError,
    HeaderReport,
    PathTooLongError,
    UnreadableDataFileError,
    values_look_misread,
)
from .info import DataFormat, FoundWhileReading, ProjDataInfo, ProjDataSource, TofTooLargeError
from .profiles import axis_profile, line_profile, sample_bilinear
from .selection import DIMENSIONS, Selection, SliceMode, TofMode
from .slices import SliceImage, SliceStats, compute_stats, finite_range
from .stir_setup import StirCheck, StirInUse, StirNotFoundError

__all__ = [
    "ARRAY_FILE_TYPES",
    "DIMENSIONS",
    "FILE_TYPES",
    "INTERFILE",
    "NUMPY_ARCHIVE",
    "NUMPY_ARRAY",
    "CompressedDataError",
    "DataFormat",
    "FoundWhileReading",
    "GeometryNote",
    "HeaderGuess",
    "HeaderMismatchError",
    "HeaderReport",
    "PathTooLongError",
    "ProjDataInfo",
    "ProjDataSource",
    "ProjDataset",
    "ScannerGeometry",
    "Selection",
    "SliceImage",
    "SliceMode",
    "SliceStats",
    "StirCheck",
    "StirInUse",
    "StirNotFoundError",
    "TofMode",
    "TofTooLargeError",
    "UnreadableDataFileError",
    "axis_profile",
    "compute_stats",
    "finite_range",
    "line_profile",
    "sample_bilinear",
    "values_look_misread",
]
