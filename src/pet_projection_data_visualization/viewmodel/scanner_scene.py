# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: what the 3D scanner view draws, as shapes in mm (numpy only, no Qt).

``build_scene`` turns the current slice, and the line of response (LOR) the profiles read, into lines,
filled polygons, the plane that carries a viewgram, and the detector boxes to highlight:

* A **sinogram** of segment 0 is a flat disc. In another segment its LORs run between two rings, and as views
  cover only 180 degrees each ring is used only in part: segments +n and -n use opposite parts.
* A **viewgram** is a set of parallel LORs, seen face on in the plane through the axis that they cross.
* A **tangential slice** holds the LORs that touch a cylinder of radius ``|s|``, in only half of its
  directions: positions +t and -t touch opposite halves.

Bins outside the detector ring, which arc-corrected data often has in its corners, have no LOR: they are left
out. With axial compression or mashed views the lines are the average of the LORs a bin merges, but the
highlighted boxes are those that any of them ends on (as far as the merged rings are known).

See ``ScannerGeometry`` for the axes and the formula of an LOR.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import Enum

import numpy as np
import numpy.typing as npt

from ..model import ScannerGeometry, Selection, SliceMode, TofMode
from .profiles import Lor
from .read_only import make_read_only, read_only
from .scanner_boxes import DetectorBoxes

SINOGRAM_FAN = math.radians(12)  # between the LORs drawn for an oblique sinogram
TANGENTIAL_FAN = math.radians(15)  # ... and for a tangential slice
ARC_STEP = math.radians(4)  # between the points of a drawn arc
RING_REACH = 0.49  # of the ring spacing: how far around its z a position lights the boxes,
#                                       if the data does not tell the rings themselves
MAX_STEPS = 4  # image panel: at most this many steps per bin

Points = npt.NDArray[np.float64]  # shape (n, 3)
Floats = npt.NDArray[np.float64]
Mask = npt.NDArray[np.bool_]


class Role(Enum):
    """What a line shows; the view picks its colour and width from it."""

    LOR = 0  # one of a few LORs drawn as examples of the slice
    OUTLINE = 1  # the edge of the slice
    MARKER = 2  # the LOR the profiles read
    TOF = 3  # the part of that LOR the TOF bin on screen covers


@dataclass(frozen=True, eq=False)
class SceneLine:
    points: Points
    role: Role
    side: int = 0  # which side of the image panel: -1, or +1 (its normal); 0 without a panel

    def __post_init__(self) -> None:
        make_read_only(self, points=self.points)


@dataclass(frozen=True, eq=False)
class ImagePanel:
    """The plane that carries the viewgram image. ``image[rows][:, columns]`` fills it evenly."""

    corners: Points  # (first s, first m), (last s, first m), (last s, last m), (first s, last m)
    normal: Floats  # unit vector along the LORs, towards their +u end
    columns: npt.NDArray[np.intp]  # the image column at each of a number of even steps from first to last s
    rows: npt.NDArray[np.intp]  # the same for m

    def __post_init__(self) -> None:
        make_read_only(self, corners=self.corners, normal=self.normal, columns=self.columns, rows=self.rows)


@dataclass(frozen=True, eq=False)
class ScannerScene:
    lines: tuple[SceneLine, ...]
    fills: tuple[Points, ...]  # translucent polygons
    panel: ImagePanel | None
    lit: npt.NDArray[np.bool_]  # which boxes the LORs of the slice end on

    def __post_init__(self) -> None:
        make_read_only(self, lit=self.lit)
        object.__setattr__(self, "fills", tuple(map(read_only, self.fills)))


def build_scene(geometry: ScannerGeometry, boxes: DetectorBoxes, sel: Selection, lor: Lor | None) -> ScannerScene:
    """The shapes of the slice ``sel`` shows, and ``lor`` if there is one (it may be from another slice)."""
    return with_lor(build_slice(geometry, boxes, sel), geometry, sel, lor)


def with_lor(scene: ScannerScene, geometry: ScannerGeometry, sel: Selection, lor: Lor | None) -> ScannerScene:
    """``scene`` (from ``build_slice``) with ``lor`` marked and, if ``sel`` shows a single TOF bin, the part
    of it that bin covers."""
    if lor is None:
        return scene
    where = lor["segment"], lor["view"], lor["axial"], lor["tangential"]
    ends = geometry.lor_ends(*where)
    if ends is None:  # outside the ring
        return scene
    lines = [SceneLine(_on_scanner(geometry, ends), Role.MARKER)]
    part = geometry.tof_part(*where, sel.tof) if sel.tof_mode is TofMode.BIN else None
    if part is not None:
        lines.append(SceneLine(_on_scanner(geometry, part), Role.TOF))
    return replace(scene, lines=(*scene.lines, *lines))


class SectorCache:
    """The sectors of the last ``build_slice``. Finding them takes nearly all the time of a sinogram's scene, and
    they are the same for its every axial position and segment."""

    def __init__(self) -> None:
        self._last: tuple[ScannerGeometry, DetectorBoxes, Floats, Floats, tuple[Mask, Mask]] | None = None

    def sectors(self, g: ScannerGeometry, boxes: DetectorBoxes, phi: Floats, s: Floats) -> tuple[Mask, Mask]:
        """``_lit_sectors`` of the same arguments."""
        if self._last is not None:
            of_g, of_boxes, of_phi, of_s, found = self._last
            if of_g is g and of_boxes is boxes and np.array_equal(of_phi, phi) and np.array_equal(of_s, s):
                return found
        found = _lit_sectors(g, boxes, phi, s)
        self._last = g, boxes, phi, s, found
        return found


def build_slice(
    geometry: ScannerGeometry, boxes: DetectorBoxes, sel: Selection, cache: SectorCache | None = None
) -> ScannerScene:
    """The shapes of the slice alone. They do not depend on the TOF bin. A ``cache`` that is kept from slice to
    slice makes it faster; the result is the same."""
    return {SliceMode.SINOGRAM: _sinogram, SliceMode.VIEWGRAM: _viewgram, SliceMode.TANGENTIAL: _tangential}[
        sel.slice_mode
    ](geometry, boxes, sel, cache or SectorCache())


# ---- the three slice types ---------------------------------------------------------------------------------
def _sinogram(g: ScannerGeometry, boxes: DetectorBoxes, sel: Selection, cache: SectorCache) -> ScannerScene:
    m, h = g.m[sel.segment][sel.axial - g.min_axial[sel.segment]], g.h[sel.segment]
    phi, s = np.array(g.phi), _inside_ring(g)
    lit = _lit(g, boxes, cache.sectors(g, boxes, phi, s), sel.segment, np.array([m]))
    if abs(h) < 0.01 * g.ring_spacing:
        widest = float(np.abs(s).max())
        circles = tuple(_arc(r, 0.0, 2 * math.pi, m) for r in (g.radius, widest) if r > 0)
        return ScannerScene(tuple(SceneLine(c, Role.OUTLINE) for c in circles), circles, None, lit)
    first, last = _view_range(phi)
    opening = np.arccos(s / g.radius)
    low, high = float(opening.min()), float(opening.max())
    lines = [SceneLine(_lor(g, angle, 0.0, m, h), Role.LOR) for angle in _fan(phi, SINOGRAM_FAN)]
    lines += [
        SceneLine(_on_scanner(g, arc), Role.OUTLINE)
        for arc in (_arc(g.radius, first + low, last + high, m + h), _arc(g.radius, first - high, last - low, m - h))
    ]
    return ScannerScene(tuple(lines), (), None, lit)


def _viewgram(g: ScannerGeometry, boxes: DetectorBoxes, sel: Selection, cache: SectorCache) -> ScannerScene:
    phi, h = g.phi[sel.view - g.min_view], g.h[sel.segment]
    s, m = np.array(g.s), np.array(g.m[sel.segment])
    across = np.array([math.cos(phi), math.sin(phi), 0.0])
    inside = _inside_ring(g)
    centre, half = (inside[0] + inside[-1]) / 2, 0.45 * (inside[-1] - inside[0])
    lines: list[SceneLine] = []
    for x in np.unique(np.linspace(centre - half, centre + half, 5)):
        for z in np.unique(np.linspace(m[0], m[-1], 3)):
            crossing = x * across + (0.0, 0.0, z)
            start, end = _lor(g, phi, float(x), float(z), h)
            lines += [
                SceneLine(np.array([start, crossing]), Role.LOR, -1),
                SceneLine(np.array([crossing, end]), Role.LOR, +1),
            ]
    (s0, s1), columns = _even_steps(s, g.ring_spacing)
    (m0, m1), rows = _even_steps(m, g.ring_spacing)
    # only the part inside the ring, in whole steps, so that every column keeps its place
    step = (s1 - s0) / len(columns)
    kept = np.flatnonzero(np.abs(s0 + (np.arange(len(columns)) + 0.5) * step) < g.radius)
    s0, s1, columns = s0 + kept[0] * step, s0 + (kept[-1] + 1) * step, columns[kept]
    corners = np.array([x * across + (0.0, 0.0, z) for x, z in ((s0, m0), (s1, m0), (s1, m1), (s0, m1))])
    panel = ImagePanel(corners, np.array([-math.sin(phi), math.cos(phi), 0.0]), columns, rows)
    lit = _lit(g, boxes, cache.sectors(g, boxes, np.array([phi]), inside), sel.segment, m)
    return ScannerScene(tuple(lines), (), panel, lit)


def _tangential(g: ScannerGeometry, boxes: DetectorBoxes, sel: Selection, cache: SectorCache) -> ScannerScene:
    s, h = g.s[sel.tangential - g.min_tangential], g.h[sel.segment]
    if abs(s) >= g.radius:
        return ScannerScene((), (), None, np.zeros(len(boxes), dtype=np.bool_))
    phi, m = np.array(g.phi), np.array(g.m[sel.segment])
    first, last = _view_range(phi)
    turn = math.pi if s < 0 else 0.0
    lines: list[SceneLine] = []
    for z in np.unique(np.linspace(m[0], m[-1], 5)):
        lines += [SceneLine(_lor(g, angle, s, float(z), h), Role.LOR) for angle in _fan(phi, TANGENTIAL_FAN)]
        if s != 0:  # at s = 0 every LOR crosses the axis: no cylinder to touch
            lines.append(SceneLine(_arc(abs(s), first + turn, last + turn, float(z)), Role.OUTLINE))
    lit = _lit(g, boxes, cache.sectors(g, boxes, phi, np.array([s])), sel.segment, m)
    return ScannerScene(tuple(lines), (), None, lit)


# ---- parts -------------------------------------------------------------------------------------------------
def _inside_ring(g: ScannerGeometry) -> Floats:
    s = np.array(g.s)
    return s[np.abs(s) < g.radius]


def _on_scanner(g: ScannerGeometry, points: Points) -> Points:
    """Points moved along the axis onto the scanner: the average of merged LORs can end beyond it."""
    half = g.axial_length / 2
    return np.column_stack([points[:, :2], np.clip(points[:, 2], -half, half)])


def _lit_sectors(g: ScannerGeometry, boxes: DetectorBoxes, phi: Floats, s: Floats) -> tuple[Mask, Mask]:
    """The sectors that the LORs of the views at ``phi``, with any of the positions ``s``, end on: at their -u
    ends and at their +u ends."""
    opening = np.arccos(s / g.radius)
    angles = _unmashed(g, phi)[:, None] + _interleaving(g, s)

    def at(end: int) -> Mask:
        sectors = np.zeros(boxes.sectors, dtype=np.bool_)
        sectors[boxes.sector_of(angles + end * opening).ravel()] = True
        return sectors

    return at(-1), at(1)


def _lit(g: ScannerGeometry, boxes: DetectorBoxes, sectors: tuple[Mask, Mask], segment: int, m: Floats) -> Mask:
    """The boxes at the ends of every LOR that ends on ``sectors`` (from ``_lit_sectors``), with any of the axial
    positions ``m`` of ``segment``."""
    lit = np.zeros((boxes.sectors, boxes.cells), dtype=np.bool_)
    reach = RING_REACH * g.ring_spacing  # a position between two rings lights the boxes of both
    rings = g.ring_z(segment, m)
    for end, around in zip((-1, 1), sectors, strict=True):
        cells = np.zeros(boxes.cells, dtype=np.bool_)
        z = np.concatenate([m + end * g.h[segment] + by for by in (-reach, reach)]) if rings is None else rings[end > 0]
        cells[boxes.cell_of(z)] = True
        lit |= around[:, None] & cells[None, :]
    return lit.ravel()


def _unmashed(g: ScannerGeometry, phi: Floats) -> Floats:
    """The angles of the views that were merged (mashed) into those at ``phi``. Unmashed views are half as many
    as the detectors of a ring."""
    if len(g.phi) < 2:
        return phi
    view, single = abs(g.phi[-1] - g.phi[0]) / (len(g.phi) - 1), 2 * math.pi / g.detectors_per_ring
    merged = max(1, round(view / single))
    spread = (merged - 1) / 2 * single
    # boxes are much wider than a degree, so there is no need for more angles than that
    return (phi[:, None] + np.linspace(-spread, spread, min(merged, 1 + math.ceil(math.degrees(2 * spread))))).ravel()


def _interleaving(g: ScannerGeometry, s: Floats) -> Floats:
    """What to add to a view's angle to get that of its LORs at ``s``. Without arc correction every second
    position joins detectors half a detector further back. STIR's angles leave that out, but it decides between
    two boxes when the LOR ends at their border."""
    single = math.pi / g.detectors_per_ring
    position = np.arcsin(s / g.radius) / single  # a whole number for a pair of detectors
    nearest = np.round(position)
    return np.where((np.abs(position - nearest) < 0.01) & (nearest % 2 == 1), -single, 0.0)


def _lor(g: ScannerGeometry, phi: float, s: float, m: float, h: float) -> Points:
    """The LOR at any position, not only at a bin's (``ScannerGeometry.lor_ends``)."""
    half = math.sqrt(g.radius**2 - s * s)
    cos, sin = math.cos(phi), math.sin(phi)
    return _on_scanner(g, np.array([(s * cos - u * sin, s * sin + u * cos, m + h * u / half) for u in (-half, half)]))


def _arc(radius: float, start: float, end: float, z: float) -> Points:
    angle = np.linspace(start, end, max(2, math.ceil((end - start) / ARC_STEP) + 1))
    return np.stack([radius * np.cos(angle), radius * np.sin(angle), np.full_like(angle, z)], axis=-1)


def _view_range(phi: Floats) -> tuple[float, float]:
    """The angles all views cover together: half a view beyond the first and the last."""
    low, high = float(phi.min()), float(phi.max())
    half = (high - low) / (len(phi) - 1) / 2 if len(phi) > 1 else 0.0
    return low - half, high + half


def _fan(phi: Floats, step: float) -> Sequence[float]:
    low, high = float(phi.min()), float(phi.max())
    return [float(angle) for angle in np.linspace(low, high, round((high - low) / step) + 1)]


def _even_steps(positions: Floats, single: float) -> tuple[tuple[float, float], npt.NDArray[np.intp]]:
    """The outer edges of bins at ``positions``, and the nearest bin at each of a number of even steps from
    one edge to the other. Tangential positions are not evenly spaced without arc correction, so there are
    enough steps for the closest bins to get one each. ``single`` is the size of a bin that is alone."""
    n = len(positions)
    if n == 1:
        return (positions[0] - single / 2, positions[0] + single / 2), np.zeros(2, dtype=np.intp)
    first = positions[0] - (positions[1] - positions[0]) / 2
    last = positions[-1] + (positions[-1] - positions[-2]) / 2
    closest = float(np.abs(np.diff(positions)).min())
    steps = min(math.ceil(abs(last - first) / closest - 1e-6), MAX_STEPS * n) if closest > 0 else n
    centres = first + (np.arange(steps) + 0.5) / steps * (last - first)
    middles = (positions[:-1] + positions[1:]) / 2  # a bin reaches halfway to its neighbours
    if last < first:
        return (float(first), float(last)), n - 1 - np.searchsorted(middles[::-1], centres)
    return (float(first), float(last)), np.searchsorted(middles, centres)
