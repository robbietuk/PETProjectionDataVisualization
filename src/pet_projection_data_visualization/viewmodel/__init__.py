# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: presentation state and commands. No Qt, no pyqtgraph, no STIR."""

from .bindings import BindingRegistry, observed_names
from .camera import ALONG_AXIS, SIDE, Camera, facing_view
from .display_image import DisplayImage
from .formatting import EMPTY_PAGE_HINT, FILE_DIALOG_FILTER, PATH_PLACEHOLDER, level_caption
from .observable import ObservableObject, Observed
from .options import (
    COLORMAP_OPTIONS,
    COLORMAPS,
    KEYBOARD_SHORTCUTS,
    LEVEL_MODE_OPTIONS,
    LINE_MODE_OPTIONS,
    PLAY_MODE_OPTIONS,
    SLICE_MODE_OPTIONS,
    TOF_MODE_OPTIONS,
    ChoiceOptions,
    ImageType,
    LevelMode,
    TofDisplay,
)
from .pane_viewmodel import (
    MAX_FPS,
    MIN_FPS,
    TOOLBAR_DIMENSIONS,
    AxisRow,
    ProjectionPaneViewModel,
    play_blocker,
    toolbar_axes,
)
from .playback import PlayMode, next_play_value
from .profiles import LineMode, LineProfile, TofProfile
from .scanner_boxes import DetectorBoxes, build_boxes
from .scanner_scene import ImagePanel, Role, ScannerScene, SceneLine, build_scene
from .stir_setup import StirSetupResult, StirSetupService, StirSetupViewModel
from .viewer_viewmodel import LoadMessage, ViewerViewModel

__all__ = [
    "ALONG_AXIS",
    "COLORMAPS",
    "COLORMAP_OPTIONS",
    "EMPTY_PAGE_HINT",
    "FILE_DIALOG_FILTER",
    "KEYBOARD_SHORTCUTS",
    "LEVEL_MODE_OPTIONS",
    "LINE_MODE_OPTIONS",
    "MAX_FPS",
    "MIN_FPS",
    "PATH_PLACEHOLDER",
    "PLAY_MODE_OPTIONS",
    "SIDE",
    "SLICE_MODE_OPTIONS",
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
    "ViewerViewModel",
    "build_boxes",
    "build_scene",
    "facing_view",
    "level_caption",
    "next_play_value",
    "observed_names",
    "play_blocker",
    "toolbar_axes",
]
