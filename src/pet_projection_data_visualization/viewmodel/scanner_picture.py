# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the 3D scanner view as flat shapes in pixels, in the order to paint them (numpy only, no Qt).

``draw_scanner`` looks at the detector boxes and the shapes of ``scanner_scene`` through a ``Camera``. No
depth buffer is needed, because everything else lies inside the detector ring: the far wall comes first and
the near wall last. ``colour_image`` and ``panel_pixels`` give the picture for a viewgram's plane.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .camera import EYE_DISTANCE, Camera
from .read_only import make_read_only
from .scanner_boxes import DetectorBoxes
from .scanner_scene import ImagePanel, Role, ScannerScene, SceneLine

SHADES = 8  # the far wall's boxes come in 0 to ``SHADES``, by how squarely they face the eye

Points = npt.NDArray[np.float64]  # shape (n, 3)
Rgba = npt.NDArray[np.uint8]  # shape (rows, columns, 4)
Polygon = list[tuple[float, float]]  # x and y (down), in pixels


@dataclass(frozen=True)
class FlatBox:
    """One face of a detector box."""

    corners: Polygon
    index: int  # of the box, in ``DetectorBoxes`` and in ``ScannerPicture.lit``
    shade: int  # 0: seen edge on, ``SHADES``: facing the eye


@dataclass(frozen=True, eq=False)
class Walls:
    """The detector boxes as the camera sees them. They depend on the camera and the size of the screen alone, not
    on the slice: ``draw_walls`` is the larger part of the work for a picture, and its result can be kept."""

    far: tuple[FlatBox, ...]  # from far to near
    far_end: tuple[Polygon, ...]  # the boxes' depth, at the end of the scanner that faces the eye
    near: tuple[FlatBox, ...]
    near_end: tuple[Polygon, ...]


@dataclass(frozen=True)
class FlatLine:
    points: Polygon
    role: Role


@dataclass(frozen=True)
class ScannerPicture:
    """In the order to paint: a later shape covers an earlier one."""

    walls: Walls  # its far wall comes first
    lit: npt.NDArray[np.bool_]  # for each box: the slice uses its detectors
    fills: list[Polygon]
    lines: list[FlatLine]  # those behind the panel, if there is one
    panel: Polygon | None  # in the order of ``ImagePanel.corners``
    lines_in_front: list[FlatLine]
    marks: list[FlatLine]  # the marked LOR and its TOF part, never covered by the slice
    # and the near wall of ``walls`` last

    def __post_init__(self) -> None:
        make_read_only(self, lit=self.lit)


def _flat(points: Points) -> Polygon:
    return [(x, y) for x, y in points[..., :2].tolist()]


def _flat_all(
    groups: list[list[Points]], camera: Camera, size: tuple[int, int], extent: float
) -> list[list[Polygon]]:
    """Each array of points on the screen, in the same groups. All are projected together: a tangential slice has
    dozens of lines, and most of the time went into numpy calls."""
    shapes = [points for group in groups for points in group]
    if not shapes:
        return [[] for _ in groups]
    flat: list[tuple[float, float]] = _flat(camera.project(np.concatenate(shapes), *size, extent))
    polygons: list[Polygon] = []
    start = 0
    for points in shapes:
        polygons.append(flat[start : start + len(points)])
        start += len(points)
    done: list[list[Polygon]] = []
    start = 0
    for group in groups:
        done.append(polygons[start : start + len(group)])
        start += len(group)
    return done


def _end(
    boxes: DetectorBoxes, inner: Points, outer: Points, drawn: npt.NDArray[np.intp], eye: Points
) -> tuple[Polygon, ...]:
    """The depth of the ``drawn`` boxes, at the end of the scanner that faces the eye. From between the planes
    of the two ends, as in a side view, neither can be seen."""
    z = EYE_DISTANCE * boxes.extent * eye[2]
    if boxes.cell_edges[0] <= z <= boxes.cell_edges[-1]:
        return ()
    cell, (a, b) = (boxes.cells - 1, (2, 3)) if z > 0 else (0, (0, 1))
    return tuple(
        _flat(np.stack([inner[i, a], inner[i, b], outer[i, b], outer[i, a]]))
        for i in drawn[drawn % boxes.cells == cell].tolist()
    )


def draw_walls(boxes: DetectorBoxes, camera: Camera, width: int, height: int) -> Walls:
    """The detector boxes on a screen of ``width`` x ``height`` pixels."""
    size, extent, eye = (max(width, 1), max(height, 1)), boxes.extent, camera.eye_direction()
    towards_eye = EYE_DISTANCE * extent * eye - boxes.inner.mean(axis=1)
    near = np.sum(boxes.normals * towards_eye, axis=1) > 0
    order = np.argsort(-np.linalg.norm(towards_eye, axis=1))  # from far to near
    far_boxes, near_boxes = order[~near[order]], order[near[order]]
    inner = camera.project(boxes.inner.reshape(-1, 3), *size, extent).reshape(-1, 4, 3)
    outer = camera.project(boxes.outer.reshape(-1, 3), *size, extent).reshape(-1, 4, 3)
    shades = np.minimum(np.rint(SHADES * np.abs(boxes.normals @ eye)).astype(int), SHADES)

    def wall(faces: Points, drawn: npt.NDArray[np.intp]) -> tuple[FlatBox, ...]:
        return tuple(FlatBox(_flat(faces[i]), i, int(shades[i])) for i in drawn.tolist())

    return Walls(
        far=wall(inner, far_boxes),
        far_end=_end(boxes, inner, outer, far_boxes, eye),
        near=wall(outer, near_boxes),
        near_end=_end(boxes, inner, outer, near_boxes, eye),
    )


def draw_scanner(
    boxes: DetectorBoxes,
    scene: ScannerScene | None,
    camera: Camera,
    width: int,
    height: int,
    walls: Walls | None = None,
) -> ScannerPicture:
    """The scanner, and the slice if there is one, on a screen of ``width`` x ``height`` pixels. ``walls``: what
    ``draw_walls`` returned for the same boxes, camera and screen, to save working them out again."""
    size, extent, eye = (max(width, 1), max(height, 1)), boxes.extent, camera.eye_direction()
    lit = scene.lit if scene is not None and len(scene.lit) == len(boxes) else np.zeros(len(boxes), dtype=np.bool_)
    lines: list[SceneLine] = []
    in_front: list[SceneLine] = []
    marks: list[SceneLine] = []
    panel = None if scene is None else scene.panel
    front = 0
    if panel is not None:  # which side of the image panel is towards the eye
        view = EYE_DISTANCE * extent * eye - panel.corners.mean(axis=0)
        front = 1 if view @ panel.normal > 0 else -1
    for line in () if scene is None else scene.lines:
        if line.role in (Role.MARKER, Role.TOF):
            marks.append(line)
        else:
            (in_front if panel is not None and line.side == front else lines).append(line)
    fills, behind, on_panel, before, marked = _flat_all(
        [
            [] if scene is None else list(scene.fills),
            [line.points for line in lines],
            [] if panel is None else [panel.corners],
            [line.points for line in in_front],
            [line.points for line in marks],
        ],
        camera,
        size,
        extent,
    )

    def flat_lines(scene_lines: list[SceneLine], polygons: list[Polygon]) -> list[FlatLine]:
        return [FlatLine(points, line.role) for line, points in zip(scene_lines, polygons, strict=True)]

    return ScannerPicture(
        walls=walls if walls is not None else draw_walls(boxes, camera, width, height),
        lit=lit,
        fills=fills,
        lines=flat_lines(lines, behind),
        panel=on_panel[0] if on_panel else None,
        lines_in_front=flat_lines(in_front, before),
        marks=flat_lines(marks, marked),
    )


@dataclass(frozen=True)
class FlatAxis:
    """One of the small x, y and z axes that show how the scanner is turned."""

    name: str
    tip: tuple[float, float]
    letter: tuple[float, float]  # the centre of its name, just beyond the tip


def draw_axes(camera: Camera, origin: tuple[float, float], length: float) -> list[FlatAxis]:
    """The axes from ``origin`` (pixels, y down), ``length`` pixels long where they lie across the screen."""
    ox, oy = origin
    axes: list[FlatAxis] = []
    for name, right, up in zip("xyz", *camera.screen_axes(), strict=True):
        dx, dy = length * float(right), -length * float(up)
        away = 1 + 7 / max(math.hypot(dx, dy), 7.0)
        axes.append(FlatAxis(name, (ox + dx, oy + dy), (ox + away * dx, oy + away * dy)))
    return axes


def colour_image(data: npt.NDArray[np.float32], levels: tuple[float, float], table: npt.NDArray[np.uint8]) -> Rgba:
    """``data`` as RGBA pixels: ``levels`` are the ends of the colour ``table``, which has a row of RGB or RGBA
    per colour. NaN is transparent."""
    lo, hi = levels
    colours = len(table)
    valid = ~np.isnan(data)
    whole = bool(valid.all())
    step = data.astype(np.float64)
    if not whole:
        step[~valid] = lo
    step -= lo
    step /= hi - lo
    step *= colours
    if not whole:
        step[~valid] = 0
    np.clip(step, 0, colours - 1, out=step)
    # a pixel is looked up as one 32-bit number, not as four bytes: several times faster for a whole slice
    rgba = table if table.shape[1] == 4 else np.concatenate([table, np.full((colours, 1), 255, np.uint8)], axis=1)
    packed = np.ascontiguousarray(rgba, dtype=np.uint8).view(np.uint32).ravel()  # bytes, whatever the table holds
    pixels = packed[step.astype(np.intp)].view(np.uint8).reshape(*data.shape, 4)
    if not whole:
        pixels[~valid] = 0
    return pixels


def panel_pixels(image: Rgba, panel: ImagePanel) -> Rgba | None:
    """``image`` with a pixel for each even step of the panel, not for each bin. None if it is the image of
    another slice: the panel's own is then on the way."""
    if int(panel.rows.max()) >= image.shape[0] or int(panel.columns.max()) >= image.shape[1]:
        return None
    return image[panel.rows][:, panel.columns]
