# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: presentation state and commands. No Qt, no pyqtgraph, no STIR."""

from .bindings import BindingRegistry, observed_names
from .camera import ALONG_AXIS, SIDE, Camera, facing_view
from .display_image import DisplayImage
from .formatting import EMPTY_PAGE_HINT, OPENED_FILE_TYPES, PATH_PLACEHOLDER, level_caption
from .observable import ObservableObject, Observed
from .options import (
    COLORMAP_OPTIONS,
    COLORMAPS,
    LEVEL_MODE_OPTIONS,
    LINE_MODE_OPTIONS,
    PLAY_MODE_OPTIONS,
    SLICE_MODE_OPTIONS,
    THEME_OPTIONS,
    TOF_MODE_OPTIONS,
    ChoiceOptions,
    ImageType,
    LevelMode,
    TofDisplay,
)
from .pane_viewmodel import (
    MAX_FPS,
    MIN_FPS,
    ProjectionPaneViewModel,
)
from .playback import PlayMode, next_play_value
from .profiles import LineMode, LineProfile, TofProfile
from .scanner_boxes import DetectorBoxes
from .scanner_scene import ImagePanel, Role, ScannerScene, SceneLine
from .stir_setup import StirSetupResult, StirSetupService, StirSetupViewModel
from .toolbar_axes import DIM_LABELS, TOOLBAR_DIMENSIONS, AxisRow
from .updates import REMIND_AFTER_MS, UpdateService, UpdateStep, UpdatesViewModel
from .viewer_viewmodel import LoadMessage, ViewerViewModel

__all__ = [
    "ALONG_AXIS",
    "COLORMAPS",
    "COLORMAP_OPTIONS",
    "DIM_LABELS",
    "EMPTY_PAGE_HINT",
    "LEVEL_MODE_OPTIONS",
    "LINE_MODE_OPTIONS",
    "MAX_FPS",
    "MIN_FPS",
    "OPENED_FILE_TYPES",
    "PATH_PLACEHOLDER",
    "PLAY_MODE_OPTIONS",
    "REMIND_AFTER_MS",
    "SIDE",
    "SLICE_MODE_OPTIONS",
    "THEME_OPTIONS",
    "TOF_MODE_OPTIONS",
    "TOOLBAR_DIMENSIONS",
    "AxisRow",
    "BindingRegistry",
    "Camera",
    "ChoiceOptions",
    "DetectorBoxes",
    "DisplayImage",
    "ImagePanel",
    "ImageType",
    "LevelMode",
    "LineMode",
    "LineProfile",
    "LoadMessage",
    "ObservableObject",
    "Observed",
    "PlayMode",
    "ProjectionPaneViewModel",
    "Role",
    "ScannerScene",
    "SceneLine",
    "StirSetupResult",
    "StirSetupService",
    "StirSetupViewModel",
    "TofDisplay",
    "TofProfile",
    "UpdateService",
    "UpdateStep",
    "UpdatesViewModel",
    "ViewerViewModel",
    "facing_view",
    "level_caption",
    "next_play_value",
    "observed_names",
]
