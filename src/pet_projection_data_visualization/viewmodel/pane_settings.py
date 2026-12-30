# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the user's choices in a pane, as plain JSON-able values, to bring back in a later session."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from .options import COLORMAPS, ImageType
from .playback import PlayMode
from .profiles import LineMode

if TYPE_CHECKING:
    from .pane_viewmodel import ProjectionPaneViewModel


def to_save(pane: ProjectionPaneViewModel) -> dict[str, object]:
    return {
        "colormap": pane.colormap,
        "reverse_colours": pane.reverse_colours,
        "log_display": pane.log_display,
        "first_image": pane.first_image.name,
        "fps": pane.fps,
        "play_mode": pane.play_mode.name,
        "collapse_tof": pane.collapse_tof,
        "show_tof_profile": pane.show_tof_profile,
        "show_line_profile": pane.show_line_profile,
        "line_mode": pane.line_mode.name,
        "show_tof_overlay": pane.show_tof_overlay,
        "show_scanner_view": pane.show_scanner_view,
    }


def restore(pane: ProjectionPaneViewModel, saved: Mapping[str, object]) -> None:
    """Give ``pane`` what ``to_save`` returned, except for unknown keys and values of the wrong kind."""
    colormap = saved.get("colormap")
    if isinstance(colormap, str) and colormap in COLORMAPS:
        pane.set_colormap(colormap)
    first_image = saved.get("first_image")
    if isinstance(first_image, str) and first_image in ImageType.__members__:
        pane.set_first_image(ImageType[first_image])
    fps = saved.get("fps")
    if isinstance(fps, int) and not isinstance(fps, bool):
        pane.set_fps(fps)
    play_mode = saved.get("play_mode")
    if isinstance(play_mode, str) and play_mode in PlayMode.__members__:
        pane.set_play_mode(PlayMode[play_mode])
    line_mode = saved.get("line_mode")
    if isinstance(line_mode, str) and line_mode in LineMode.__members__:
        pane.set_line_mode(LineMode[line_mode])
    switches: dict[str, Callable[[bool], None]] = {
        "reverse_colours": pane.set_reverse_colours,
        "log_display": pane.set_log_display,
        "collapse_tof": pane.set_collapse_tof,
        "show_tof_profile": pane.set_show_tof_profile,
        "show_line_profile": pane.set_show_line_profile,
        "show_tof_overlay": pane.set_show_tof_overlay,
        "show_scanner_view": pane.set_show_scanner_view,
    }
    for key, switch in switches.items():
        value = saved.get(key)
        if isinstance(value, bool):
            switch(value)
