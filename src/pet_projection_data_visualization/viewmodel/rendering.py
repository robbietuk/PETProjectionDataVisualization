# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: everything needed to show one slice, worked out before any of it is shown."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from ..model import ProjDataset, Selection, SliceImage, SliceStats, finite_range
from .display_image import display_values
from .levels import LevelLock, min_span


@dataclass(frozen=True)
class Rendered:
    # guardlint: ignore[python/no-model-through-viewmodel] only between the pane view model and this module; the view gets a DisplayImage
    image: SliceImage
    # guardlint: ignore[python/shown-arrays-are-read-only] only between the pane view model and this module; the view gets a DisplayImage, which makes it read-only
    display: npt.NDArray[np.float32]
    levels: tuple[float, float]
    # guardlint: ignore[python/no-model-through-viewmodel] only between the pane view model and this module; the view gets a DisplayImage
    stats: SliceStats


def render(dataset: ProjDataset, sel: Selection, lock: LevelLock | None, log_display: bool) -> Rendered:
    """The slice of ``sel``; raises if it cannot be read. Locked levels depend only on ``lock`` and the display
    scale, never on the slice."""
    image = dataset.slice(sel)
    disp = display_values(image.data, log_display)
    lo, hi = lock.shown(log_display) if lock is not None else (finite_range(disp) or (0.0, 1.0))
    if hi <= lo:
        hi = lo + min_span(lo)
    return Rendered(image, disp, (float(lo), float(hi)), dataset.stats(image))
