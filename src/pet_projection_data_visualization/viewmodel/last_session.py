# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the data that was open when the viewer was closed, as text to store, and the start page's
messages about it."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from .camera import MAX_ELEVATION, MAX_ZOOM, MIN_ZOOM, Camera
from .saved_position import entries, numbers


@dataclass(frozen=True)
class LastSession:
    name: str  # of the data set, for messages
    path: str  # absolute; "" for the demo data
    position: dict[str, object] = field(default_factory=dict)  # see ``ProjectionPaneViewModel.position``
    camera: Camera | None = None  # of the 3D scanner view
    after_restart: bool = False  # reopen it at the next start, also if the user has switched that off

    def text(self) -> str:
        camera = self.camera
        return json.dumps(
            {
                "name": self.name,
                "path": self.path,
                "position": self.position,
                "camera": None if camera is None else [camera.azimuth, camera.elevation, camera.zoom],
                "after_restart": self.after_restart,
            }
        )

    @classmethod
    def from_text(cls, text: str) -> LastSession | None:
        """What ``text()`` returned, also of another version; None if it is damaged."""
        try:
            saved = entries(json.loads(text))
        # guardlint: ignore[exceptions/no-silent-fallback] a damaged settings file must not stop the viewer
        except (ValueError, RecursionError):
            return None
        name, path = saved.get("name"), saved.get("path")
        if not isinstance(name, str) or not name or not isinstance(path, str):
            return None
        return cls(
            name, path, entries(saved.get("position")), _camera(saved.get("camera")), saved.get("after_restart") is True
        )


def _camera(value: object) -> Camera | None:
    saved = numbers(value, 3)
    if saved is None:
        return None
    azimuth, elevation, zoom = saved
    in_range = abs(azimuth) <= 180 and abs(elevation) <= MAX_ELEVATION and MIN_ZOOM <= zoom <= MAX_ZOOM
    return Camera(azimuth, elevation, zoom) if in_range else None


def opening(name: str) -> str:
    return f"Opening {name} where you left off..."


def not_finished(name: str) -> str:
    return f"The viewer closed while it was opening {name} the last time, so it did not open it again by itself."


def not_there(name: str) -> str:
    return f"{name}, which was open the last time, is not there now. It may have been moved, or its drive may not be connected."


def could_not_open(name: str) -> str:
    return f"{name}, which was open the last time, could not be opened."
