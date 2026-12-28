# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Turn whatever the user hands us (path, STIR object, source) into a ``ProjDataSource``."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TypeGuard

from ..model.file_types import ARRAY_FILE_TYPES
from ..model.info import ProjDataSource
from .array_source import ArraySource


def _is_source(obj: object) -> TypeGuard[ProjDataSource]:
    """Duck-typed on purpose (not ``isinstance(obj, ProjDataSource)``, which skips dynamic attributes)."""
    return hasattr(obj, "info") and hasattr(obj, "get_segment")


def _is_stir_projdata(obj: object) -> bool:
    """Answered without importing STIR. A ``stir.ProjDataInfo`` shares many methods, but does not have this one."""
    # guardlint: ignore[attributes/no-dynamic-access] isinstance with a Protocol misses wrappers that use __getattr__
    return hasattr(obj, "get_segment_by_view")


def make_source(obj: object, stir_path: str | None = None) -> ProjDataSource:
    """``obj`` may be a path (``.npy``/``.npz``, or a STIR file such as ``.hs``), an existing
    ``ProjDataSource``, or a ``stir.ProjData`` object."""
    if isinstance(obj, (str, os.PathLike)) and Path(obj).is_dir():
        # else numpy or STIR would refuse it, or a missing STIR installation would be reported
        raise IsADirectoryError(f"{os.fspath(obj)} is a folder, not a projection data file")
    if isinstance(obj, (str, os.PathLike)) and Path(obj).suffix.lower() in ARRAY_FILE_TYPES:
        return ArraySource.from_file(obj)
    if not isinstance(obj, (str, os.PathLike)) and _is_source(obj):
        return obj
    if not isinstance(obj, (str, os.PathLike)) and not _is_stir_projdata(obj):
        raise TypeError(
            f"cannot show an object of type '{type(obj).__name__}'. Pass a file path, a stir.ProjData, or numpy arrays "
            "as pet_projection_data_visualization.sources.ArraySource({segment number: array})"
        )
    if isinstance(obj, (str, os.PathLike)) and not Path(obj).exists():
        # checked here so a typo is reported as such, not as a missing STIR installation
        raise FileNotFoundError(f"No such file: {os.fspath(obj)}")
    from ..stir_interface import open_stir_source  # lazy: keeps non-STIR use free of that layer

    return open_stir_source(obj, stir_path=stir_path)
