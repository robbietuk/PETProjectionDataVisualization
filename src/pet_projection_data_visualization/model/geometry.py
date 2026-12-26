# SPDX-License-Identifier: Apache-2.0
"""Where the bins of a data set lie in its scanner, in mm. No Qt, no STIR.

The axes are STIR's, with z measured from the scanner centre: x points right when looking from the bed into
the gantry, y points down and z points towards the bed. That is a **left-handed** system.

The line of response (LOR) of a bin on a cylindrical scanner of radius R, with U = sqrt(R^2 - s^2)::

    p(u) = (s cos(phi) - u sin(phi),  s sin(phi) + u cos(phi),  m + h u / U),    -U <= u <= U

``phi`` depends only on the view, ``s`` on the tangential position, ``m`` on the segment and axial position,
and ``h`` (half the axial distance between the two detectors) on the segment. A TOF bin at position ``k``
is centred at ``u = -k``. ``tests/stir_interface/test_real_stir_geometry.py`` checks this against STIR.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

NO_GEOMETRY: Final = "No scanner geometry in this data"
CYLINDRICAL_ONLY: Final = "The 3D view supports cylindrical scanners only"

Points = npt.NDArray[np.float64]      # shape (n, 3): x, y, z in mm


def _at(table: Sequence[float], first: int, number: int, axis: str) -> float:
    """The entry of bin ``number`` in a table that starts at bin ``first``; never wraps around."""
    if not first <= number < first + len(table):
        raise IndexError(f"{axis} {number} is outside {first}..{first + len(table) - 1}")
    return table[number - first]


@dataclass(frozen=True)
class ScannerGeometry:
    """A cylindrical scanner and the position of every bin in it. Tables hold one entry per bin number,
    starting at the ``min_*`` next to them. Raises ``ValueError`` for a geometry that cannot be drawn."""

    radius: float                         # effective ring radius: where the LORs end
    ring_spacing: float
    num_rings: int
    detectors_per_ring: int
    tilt: float                           # angle of the first detector, in radians
    crystals_per_block: tuple[int, int]   # (around the ring, along the axis); 0 = unknown
    min_view: int
    phi: tuple[float, ...]                # radians, by view
    min_tangential: int
    s: tuple[float, ...]                  # by tangential position
    min_axial: dict[int, int]             # by segment
    m: dict[int, tuple[float, ...]]       # by segment, then axial position
    h: dict[int, float]                   # by segment
    min_tof: int = 0
    k: tuple[float, ...] | None = None    # by TOF bin; None for non-TOF data
    invented: bool = False                # made up for the demo, not a real scanner

    def __post_init__(self) -> None:
        if min(self.radius, self.ring_spacing, self.num_rings, self.detectors_per_ring) <= 0:
            raise ValueError("the scanner's radius, ring spacing, rings and detectors must be positive")
        if not self.m or not self.m.keys() == self.h.keys() == self.min_axial.keys():
            raise ValueError("m, h and min_axial must have the same segments, at least one")
        if not (self.phi and self.s and all(self.m.values())):
            raise ValueError("every table needs at least one entry")
        if self.k is not None and len(self.k) < 2:
            raise ValueError("TOF data needs at least two TOF bins; use k=None for non-TOF data")
        numbers = [self.radius, self.ring_spacing, self.tilt, *self.phi, *self.s, *self.h.values(),
                   *(z for row in self.m.values() for z in row), *(self.k or ())]
        if not all(math.isfinite(x) for x in numbers):
            raise ValueError("the geometry holds a number that is not finite")
        if max(abs(s) for s in self.s) >= self.radius:
            raise ValueError("a tangential position lies outside the detector ring")

    @property
    def axial_length(self) -> float:
        return self.num_rings * self.ring_spacing

    def lor_ends(self, segment: int, view: int, axial: int, tangential: int) -> Points:
        """The two detector points of a bin's LOR, shape (2, 3): at u = -U, then at u = +U."""
        half = self._half_length(tangential)
        return self._points(segment, view, axial, tangential, (-half, half))

    def tof_part(self, segment: int, view: int, axial: int, tangential: int, tof: int) -> Points | None:
        """The part of a bin's LOR that TOF bin ``tof`` covers, shape (2, 3), clipped to the LOR. None for
        non-TOF data, or if the TOF bin lies outside the scanner. It reaches halfway to the neighbouring
        TOF bins; the first and last bin have one neighbour and are taken to be symmetric."""
        if self.k is None:
            return None
        k = _at(self.k, self.min_tof, tof, "TOF bin")
        i, last = tof - self.min_tof, len(self.k) - 1
        before = self.k[i - 1] if i > 0 else 2 * k - self.k[1]
        after = self.k[i + 1] if i < last else 2 * k - self.k[last - 1]
        u0, u1 = sorted((-(before + k) / 2, -(k + after) / 2))
        half = self._half_length(tangential)
        u0, u1 = max(u0, -half), min(u1, half)
        return self._points(segment, view, axial, tangential, (u0, u1)) if u0 < u1 else None

    def _half_length(self, tangential: int) -> float:
        return math.sqrt(self.radius ** 2 - _at(self.s, self.min_tangential, tangential, "tangential position") ** 2)

    def _points(self, segment: int, view: int, axial: int, tangential: int, us: tuple[float, float]) -> Points:
        phi = _at(self.phi, self.min_view, view, "view")
        s = _at(self.s, self.min_tangential, tangential, "tangential position")
        m = _at(self.m[segment], self.min_axial[segment], axial, "axial position")
        slope = self.h[segment] / self._half_length(tangential)
        cos, sin = math.cos(phi), math.sin(phi)
        return np.array([(s * cos - u * sin, s * sin + u * cos, m + slope * u) for u in us], dtype=np.float64)
