# SPDX-License-Identifier: Apache-2.0
"""Where the bins of a data set lie in its scanner, in mm. No Qt, no STIR.

The axes are STIR's, with z measured from the scanner centre: x points right when looking from the bed into
the gantry, y points down and z points towards the bed. That is a **left-handed** system.

The line of response (LOR) of a bin on a cylindrical scanner of radius R, with U = sqrt(R^2 - s^2)::

    p(u) = (s cos(phi) - u sin(phi),  s sin(phi) + u cos(phi),  m + h u / U),    -U <= u <= U

``phi`` depends only on the view, ``s`` on the tangential position, ``m`` on the segment and axial position,
and ``h`` (half the axial distance between the two detectors) on the segment. With axial compression a bin
merges the LORs of several pairs of rings: ``m`` and ``h`` are their average, which at the first and last
axial positions can end beyond the scanner; ``ring_z`` gives the rings themselves. A TOF bin at position ``k``
is centred at ``u = -k``. ``tests/stir_interface/test_real_stir_geometry.py`` checks this against STIR.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum

import numpy as np
import numpy.typing as npt

Points = npt.NDArray[np.float64]  # shape (n, 3): x, y, z in mm
Floats = npt.NDArray[np.float64]


class GeometryNote(Enum):
    """Why a data set has no ``ScannerGeometry``."""

    MISSING = "missing"  # the data does not say what its scanner looks like
    UNREADABLE = "unreadable"  # it does, but the positions of its bins could not be worked out
    NOT_CYLINDRICAL = "not cylindrical"  # a block or generic scanner, which ``ScannerGeometry`` cannot describe


def _at(table: Sequence[float], first: int, number: int, axis: str) -> float:
    """The entry of bin ``number`` in a table that starts at bin ``first``; never wraps around."""
    if not first <= number < first + len(table):
        raise IndexError(f"{axis} {number} is outside {first}..{first + len(table) - 1}")
    return table[number - first]


@dataclass(frozen=True)
class ScannerGeometry:
    """A cylindrical scanner and the position of every bin in it. Tables hold one entry per bin number,
    starting at the ``min_*`` next to them. Raises ``ValueError`` for a geometry that cannot be drawn."""

    radius: float  # effective ring radius: where the LORs end
    ring_spacing: float
    num_rings: int
    detectors_per_ring: int
    # detector d is at (radius sin(psi), -radius cos(psi)) with psi = tilt + 2 pi d / detectors_per_ring, in
    # radians: without tilt the first one is at -y, a quarter turn away from where phi starts
    tilt: float
    crystals_per_block: tuple[int, int]  # (around the ring, along the axis); 0 = unknown
    min_view: int
    phi: tuple[float, ...]  # radians, by view
    min_tangential: int
    s: tuple[float, ...]  # by tangential position
    min_axial: dict[int, int]  # by segment
    m: dict[int, tuple[float, ...]]  # by segment, then axial position
    h: dict[int, float]  # by segment
    min_tof: int = 0
    k: tuple[float, ...] | None = None  # by TOF bin; None for non-TOF data
    # by segment: the lowest and highest ring difference merged in it, last ring minus first; None = unknown
    ring_differences: dict[int, tuple[int, int]] | None = None
    invented: bool = False  # made up for the demo, not a real scanner

    def __post_init__(self) -> None:
        if min(self.radius, self.ring_spacing, self.num_rings, self.detectors_per_ring) <= 0:
            raise ValueError("the scanner's radius, ring spacing, rings and detectors must be positive")
        if not self.m or not self.m.keys() == self.h.keys() == self.min_axial.keys():
            raise ValueError("m, h and min_axial must have the same segments, at least one")
        if not (self.phi and self.s and all(self.m.values())):
            raise ValueError("every table needs at least one entry")
        if self.k is not None and len(self.k) < 2:
            raise ValueError("TOF data needs at least two TOF bins; use k=None for non-TOF data")
        numbers = [
            self.radius,
            self.ring_spacing,
            self.tilt,
            *self.phi,
            *self.s,
            *self.h.values(),
            *(z for row in self.m.values() for z in row),
            *(self.k or ()),
        ]
        if not all(math.isfinite(x) for x in numbers):
            raise ValueError("the geometry holds a number that is not finite")
        # some may: arc-corrected data often has bins beyond the ring, which no LOR reaches
        if min(abs(s) for s in self.s) >= self.radius:
            raise ValueError("every tangential position lies outside the detector ring")
        if self.ring_differences is not None and self.ring_differences.keys() != self.m.keys():
            raise ValueError("ring_differences must have the same segments as m")

    @property
    def axial_length(self) -> float:
        return self.num_rings * self.ring_spacing

    def lor_ends(self, segment: int, view: int, axial: int, tangential: int) -> Points | None:
        """The two detector points of a bin's LOR, shape (2, 3): at u = -U, then at u = +U. None for a
        tangential position outside the ring."""
        half = self._half_length(tangential)
        return None if half is None else self._points(segment, view, axial, tangential, (-half, half))

    def tof_part(self, segment: int, view: int, axial: int, tangential: int, tof: int) -> Points | None:
        """The part of a bin's LOR that TOF bin ``tof`` covers, shape (2, 3), clipped to the LOR. None for
        non-TOF data, or if the bin lies outside the scanner. It reaches halfway to the neighbouring
        TOF bins; the first and last bin have one neighbour and are taken to be symmetric."""
        if self.k is None:
            return None
        k = _at(self.k, self.min_tof, tof, "TOF bin")
        i, last = tof - self.min_tof, len(self.k) - 1
        before = self.k[i - 1] if i > 0 else 2 * k - self.k[1]
        after = self.k[i + 1] if i < last else 2 * k - self.k[last - 1]
        u0, u1 = sorted((-(before + k) / 2, -(k + after) / 2))
        half = self._half_length(tangential)
        if half is None:
            return None
        u0, u1 = max(u0, -half), min(u1, half)
        return self._points(segment, view, axial, tangential, (u0, u1)) if u0 < u1 else None

    def ring_z(self, segment: int, m: Floats) -> tuple[Floats, Floats] | None:
        """The z of the detector rings that the LORs merged at the axial positions ``m`` really end on: at
        their -u ends and at their +u ends. None if the data does not say which rings it merged."""
        if self.ring_differences is None:
            return None
        middle = (self.num_rings - 1) / 2
        both = 2 * (m / self.ring_spacing + middle)  # the sum of the two ring numbers
        total = np.rint(both)
        if not np.allclose(both, total, atol=0.1):
            return None
        low, high = self.ring_differences[segment]
        difference = np.arange(low, high + 1)[:, None]
        first, last = (total - difference) / 2, (total + difference) / 2
        real = (
            ((total + difference) % 2 == 0)
            & (np.minimum(first, last) >= 0)
            & (np.maximum(first, last) < self.num_rings)
        )
        if not real.any():
            return None
        return (first[real] - middle) * self.ring_spacing, (last[real] - middle) * self.ring_spacing

    def _half_length(self, tangential: int) -> float | None:
        square = self.radius**2 - _at(self.s, self.min_tangential, tangential, "tangential position") ** 2
        return math.sqrt(square) if square > 0 else None

    def _points(self, segment: int, view: int, axial: int, tangential: int, us: tuple[float, float]) -> Points:
        phi = _at(self.phi, self.min_view, view, "view")
        s = _at(self.s, self.min_tangential, tangential, "tangential position")
        m = _at(self.m[segment], self.min_axial[segment], axial, "axial position")
        slope = self.h[segment] / math.sqrt(self.radius**2 - s * s)
        cos, sin = math.cos(phi), math.sin(phi)
        return np.array([(s * cos - u * sin, s * sin + u * cos, m + slope * u) for u in us], dtype=np.float64)
