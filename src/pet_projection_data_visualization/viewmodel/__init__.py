# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: presentation state and commands. No Qt, no pyqtgraph, no STIR."""

from .bindings import BindingRegistry, observed_names
from .observable import ObservableObject, Observed
from .options import (
    COLORMAP_OPTIONS,
    COLORMAPS,
    LEVEL_MODE_OPTIONS,
    SLICE_MODE_OPTIONS,
    TOF_MODE_OPTIONS,
    ChoiceOptions,
    LevelMode,
)
from .stir_setup import StirSetupService, StirSetupViewModel
from .viewer_viewmodel import DimensionState, DisplayImage, TofProfile, ViewerViewModel

__all__ = [
    "COLORMAPS",
    "COLORMAP_OPTIONS",
    "LEVEL_MODE_OPTIONS",
    "SLICE_MODE_OPTIONS",
    "TOF_MODE_OPTIONS",
    "BindingRegistry",
    "ChoiceOptions",
    "DimensionState",
    "DisplayImage",
    "LevelMode",
    "ObservableObject",
    "Observed",
    "StirSetupService",
    "StirSetupViewModel",
    "TofProfile",
    "ViewerViewModel",
    "observed_names",
]
