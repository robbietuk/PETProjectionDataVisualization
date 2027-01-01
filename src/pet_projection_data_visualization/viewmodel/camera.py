# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the camera of the 3D scanner view (numpy only, no Qt).

It looks at the scanner's centre from outside. The axes are the scanner's (see ``ScannerGeometry``): x right
as seen from the bed, y down, z towards the bed. They are left-handed, hence the minus sign in ``_axes``;
without it every picture would be a mirror image.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np
import numpy.typing as npt

EYE_DISTANCE = 3.4  # from the scanner's centre, in units of its bounding radius
MAX_ELEVATION = 89.0  # degrees; straight up or down has no "right"
MIN_ZOOM, MAX_ZOOM = 0.5, 5.0

Vector = npt.NDArray[np.float64]  # shape (3,)
Points = npt.NDArray[np.float64]  # shape (n, 3)


@dataclass(frozen=True)
class Camera:
    """Where the scanner is seen from. Immutable: every method returns a new camera."""

    azimuth: float = -52.0  # degrees; 0 looks from the bed along the axis
    elevation: float = 20.0  # degrees above the horizontal
    zoom: float = 1.0

    def rotated(self, d_azimuth: float, d_elevation: float) -> Camera:
        elevation = min(max(self.elevation + d_elevation, -MAX_ELEVATION), MAX_ELEVATION)
        return replace(self, azimuth=(self.azimuth + d_azimuth + 180) % 360 - 180, elevation=elevation)

    def zoomed(self, factor: float) -> Camera:
        return replace(self, zoom=min(max(self.zoom * factor, MIN_ZOOM), MAX_ZOOM))

    def eye_direction(self) -> Vector:
        """Unit vector from the scanner's centre to the eye (not to be written to)."""
        return _basis(self.azimuth, self.elevation)[0]

    def screen_axes(self) -> tuple[Vector, Vector]:
        """Unit vectors that point right and up on the screen (not to be written to)."""
        _, right, up = _basis(self.azimuth, self.elevation)
        return right, up

    def project(self, points: Points, width: float, height: float, extent: float) -> Points:
        """Perspective projection of ``points`` (mm) on a ``width`` x ``height`` screen: for each point its
        x, its y (down) and its distance along the line of sight. ``extent`` is the scanner's bounding
        radius: at zoom 1 a sphere of that size just fits the shorter side."""
        eye = self.eye_direction()
        right, up = self.screen_axes()
        distance = EYE_DISTANCE * extent - points @ eye
        scale = self.zoom * min(width, height) / 2 * math.sqrt(EYE_DISTANCE**2 - 1)
        return np.stack(
            [width / 2 + scale * (points @ right) / distance, height / 2 - scale * (points @ up) / distance, distance],
            axis=-1,
        )


@lru_cache(maxsize=64)
def _basis(azimuth: float, elevation: float) -> tuple[Vector, Vector, Vector]:
    """The eye's direction, and right and up on the screen, for a camera at these angles. Kept: a picture asks
    for them several times, and a step to another slice asks for the same camera again."""
    a, e = math.radians(azimuth), math.radians(elevation)
    eye = np.array([math.sin(a) * math.cos(e), -math.sin(e), math.cos(a) * math.cos(e)])
    side = np.cross(np.array([0.0, -1.0, 0.0]), eye)
    side /= np.linalg.norm(side)
    right, up = -side, np.cross(eye, side)
    for vector in (eye, right, up):
        vector.flags.writeable = False
    return eye, right, up


ALONG_AXIS = Camera(0.0, 0.0)  # from the bed
SIDE = Camera(-90.0, 0.0)


def facing_view(phi: float) -> Camera:
    """Looking along the lines of response of the view at angle ``phi`` (radians)."""
    elevation = math.degrees(math.asin(min(max(-math.cos(phi), -1.0), 1.0)))
    return Camera(-90.0 if math.sin(phi) >= 0 else 90.0, min(max(elevation, -MAX_ELEVATION), MAX_ELEVATION))
