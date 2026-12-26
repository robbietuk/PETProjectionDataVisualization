# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: presentation state and commands. No Qt, no pyqtgraph, no STIR."""

from .observable import ObservableObject, Observed
from .bindings import BindingRegistry, observed_names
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
    LevelMode,
)
from .playback import PlayMode, next_play_value
from .readout import Corner, readout_corner
from .profiles import LineMode, LineProfile, TofProfile
from .camera import ALONG_AXIS, SIDE, Camera, facing_view
from .scanner_boxes import DetectorBoxes, build_boxes
from .scanner_scene import ImagePanel, Role, ScannerScene, SceneLine, build_scene
from .pane_viewmodel import AxisRow, DisplayImage, ProjectionPaneViewModel, play_blocker, toolbar_axes
from .stir_setup import StirSetupService, StirSetupViewModel
from .viewer_viewmodel import ViewerViewModel

__all__ = [
    "ALONG_AXIS",
    "AxisRow",
    "BindingRegistry",
    "COLORMAPS",
    "COLORMAP_OPTIONS",
    "Camera",
    "ChoiceOptions",
    "Corner",
    "DetectorBoxes",
    "DisplayImage",
    "ImagePanel",
    "KEYBOARD_SHORTCUTS",
    "LEVEL_MODE_OPTIONS",
    "LINE_MODE_OPTIONS",
    "LevelMode",
    "LineMode",
    "LineProfile",
    "ObservableObject",
    "Observed",
    "PLAY_MODE_OPTIONS",
    "PlayMode",
    "ProjectionPaneViewModel",
    "Role",
    "SIDE",
    "SLICE_MODE_OPTIONS",
    "ScannerScene",
    "SceneLine",
    "StirSetupService",
    "StirSetupViewModel",
    "TOF_MODE_OPTIONS",
    "TofProfile",
    "ViewerViewModel",
    "build_boxes",
    "build_scene",
    "facing_view",
    "next_play_value",
    "observed_names",
    "play_blocker",
    "readout_corner",
    "toolbar_axes",
]
