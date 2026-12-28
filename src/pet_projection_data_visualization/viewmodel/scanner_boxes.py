# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the detector ring of the 3D scanner view as a few hundred boxes (numpy only, no Qt).

One box is one detector block, or several merged ones: a total-body scanner has thousands of blocks, far
more than can be drawn smoothly or told apart. Only the boxes get coarser; everything else in the 3D view
keeps its exact position.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from ..model import ScannerGeometry
from .read_only import make_read_only

MAX_BOXES = 400
MIN_SECTORS = 8  # fewer do not look like a ring
FALLBACK_SECTORS = 32  # when the scanner's blocks are not known
DEPTH = 0.11  # of the radius; STIR does not know the length of a crystal
GAP = 0.10  # between neighbouring boxes, of their size

Floats = npt.NDArray[np.float64]


@dataclass(frozen=True, eq=False)
class DetectorBoxes:
    """Box ``i = sector * cells + cell``. Faces have the corners (-,-), (+,-), (+,+), (-,+) in (around, z)."""

    inner: Floats  # (boxes, 4, 3): the face the LORs end on, touching the ring
    outer: Floats  # (boxes, 4, 3)
    normals: Floats  # (boxes, 3): unit vectors pointing outwards
    extent: float  # radius of a sphere around all boxes
    first_angle: float  # where sector 0 starts: a ring angle atan2(y, x), in radians
    sector_edges: Floats  # (sectors + 1,): from there, in turns, 0 to 1
    cell_edges: Floats  # (cells + 1,): z in mm

    def __post_init__(self) -> None:
        make_read_only(
            self,
            inner=self.inner,
            outer=self.outer,
            normals=self.normals,
            sector_edges=self.sector_edges,
            cell_edges=self.cell_edges,
        )

    @property
    def sectors(self) -> int:
        return len(self.sector_edges) - 1

    @property
    def cells(self) -> int:
        return len(self.cell_edges) - 1

    def __len__(self) -> int:
        return self.sectors * self.cells

    def sector_of(self, angle: Floats) -> npt.NDArray[np.intp]:
        """The sector at each ring angle ``atan2(y, x)``."""
        turns = ((angle - self.first_angle) / (2 * math.pi)) % 1.0
        # the last modulo: rounding can make ``turns`` exactly 1
        return (np.searchsorted(self.sector_edges, turns, side="right") - 1) % self.sectors

    def cell_of(self, z: Floats) -> npt.NDArray[np.intp]:
        """The cell at each axial position; the first or last one beyond the scanner's ends."""
        return np.clip(np.searchsorted(self.cell_edges, z, side="right") - 1, 0, self.cells - 1)


def _merge(around: int, along: int, width: float, length: float) -> tuple[int, int]:
    """How many blocks to merge (around the ring, along the axis) to get at most ``MAX_BOXES``: the choice
    whose boxes are closest to square, without giving up more of them than needed."""
    if around * along <= MAX_BOXES:
        return 1, 1
    best, choice = math.inf, (1, 1)
    for a in range(1, around + 1):
        sectors = math.ceil(around / a)
        if sectors < MIN_SECTORS:
            break
        for b in range(1, along + 1):
            boxes = sectors * math.ceil(along / b)
            if boxes > MAX_BOXES:
                continue
            score = abs(math.log(a * width / (b * length))) + math.log(MAX_BOXES / boxes)
            if score < best:
                best, choice = score, (a, b)
    return choice


def _edges(crystals: int, per_block: int, merged: int) -> Floats:
    """Edges of the blocks of a row of crystals, merged ``merged`` at a time, from 0 to 1; the last box may
    be smaller."""
    return np.append(np.arange(0, crystals, per_block * merged), crystals) / crystals


def build_boxes(geometry: ScannerGeometry) -> DetectorBoxes:
    radius, length = geometry.radius, geometry.axial_length
    n, (t, a) = geometry.detectors_per_ring, geometry.crystals_per_block
    rings = geometry.num_rings
    # each direction on its own; unknown blocks become equal parts (as if of one crystal each)
    if t == 0 or n % t != 0 or n // t < MIN_SECTORS:
        n, t = FALLBACK_SECTORS, 1
    # some scanners count a gap between blocks as a ring, which is missing after the last block
    if a == 0 or (rings % a != 0 and (rings + 1) % a != 0):
        rings, a = min(max(1, round(length / (2 * math.pi * radius / (n // t)))), MAX_BOXES), 1
    around, along = n // t, math.ceil(rings / a)
    merge_t, merge_a = _merge(around, along, 2 * math.pi * radius / around, length / along)
    sector_edges = _edges(n, t, merge_t)
    cell_edges = (_edges(rings, a, merge_a) - 0.5) * length
    # crystal d is centred at the ring angle tilt + 2 pi d / n - pi / 2, so the first one starts half a crystal before
    first_angle = geometry.tilt - math.pi / 2 - math.pi / geometry.detectors_per_ring

    middle = first_angle + math.pi * (sector_edges[:-1] + sector_edges[1:])
    half_width = radius * np.tan(math.pi * np.diff(sector_edges)) * (1 - GAP)
    z = (cell_edges[:-1] + cell_edges[1:]) / 2
    half_length = np.diff(cell_edges) / 2 * (1 - GAP)
    angle, z = (grid.ravel() for grid in np.meshgrid(middle, z, indexing="ij"))
    half_width, half_length = (grid.ravel() for grid in np.meshgrid(half_width, half_length, indexing="ij"))
    cos, sin = np.cos(angle), np.sin(angle)

    def face(r: float) -> Floats:
        return np.stack(
            [
                np.stack([r * cos - u * half_width * sin, r * sin + u * half_width * cos, z + v * half_length], axis=-1)
                for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))
            ],
            axis=1,
        )

    outer = face(radius * (1 + DEPTH))
    return DetectorBoxes(
        face(radius),
        outer,
        np.stack([cos, sin, np.zeros_like(cos)], axis=-1),
        float(np.linalg.norm(outer, axis=-1).max()),
        first_angle,
        sector_edges,
        cell_edges,
    )
