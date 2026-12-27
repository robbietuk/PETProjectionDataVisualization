# SPDX-License-Identifier: Apache-2.0
"""The simplified detector ring of the 3D scanner view."""

import numpy as np
import pytest

from pet_projection_data_visualization.viewmodel.scanner_boxes import DEPTH, MAX_BOXES, build_boxes
from scanner_geometries import geometry


@pytest.mark.parametrize(
    ("detectors", "rings", "crystals", "radius", "spacing", "expected"),
    [
        (576, 24, (9, 6), 414.5, 6.54, (64, 4)),  # Discovery 690: not merged
        (504, 64, (9, 8), 335.0, 4.0625, (56, 4)),  # mMR: 448 blocks become 224
        (592, 280, (8, 8), 389.0, 3.9655, (25, 12)),  # total body: 2,590 blocks become 300
        (594, 280, (8, 8), 389.0, 3.9655, None),  # does not divide: fallback, still at most 400
        (672, 55, (14, 14), 428.0, 4.054, (48, 4)),  # mCT: a missing ring after the last block
        (672, 55, (14, 14), 60.0, 4.054, (48, 4)),  # ... whatever the size of the ring
        (576, 25, (9, 6), 414.5, 6.54, (64, 4)),  # only the blocks along the axis are unknown
        (577, 24, (9, 6), 414.5, 6.54, (32, 4)),  # only those around the ring are
        (576, 24, (0, 0), 414.5, 1e12, None),  # absurd ring spacing: must not take forever
        (576, 24, (0, 0), 414.5, 6.54, (32, 2)),  # unknown blocks
        (20, 1, (10, 1), 100.0, 5.0, (32, 1)),  # two blocks are no ring
    ],
)
def test_box_counts(detectors, rings, crystals, radius, spacing, expected):
    boxes = build_boxes(geometry(detectors, rings, crystals, radius, spacing, segments=0))
    assert len(boxes) == boxes.sectors * boxes.cells == len(boxes.inner) == len(boxes.normals) <= MAX_BOXES
    if expected is not None:
        assert (boxes.sectors, boxes.cells) == expected


@pytest.mark.parametrize("tilt", [0.0, 0.3, -2.0])
@pytest.mark.parametrize(("detectors", "crystals"), [(576, 9), (592, 8), (594, 8), (504, 9)])
def test_every_crystal_centre_is_inside_its_own_sector(detectors, crystals, tilt):
    boxes = build_boxes(geometry(detectors, 280, (crystals, 8), tilt=tilt))
    psi = tilt + 2 * np.pi * np.arange(detectors) / detectors
    x, y = np.sin(psi), -np.cos(psi)  # where STIR puts crystal d
    sector = boxes.sector_of(np.arctan2(y, x))
    assert (np.diff(sector) >= 0).all() and set(sector) == set(range(boxes.sectors))  # in order, none unused
    towards = boxes.normals[sector * boxes.cells]  # and the box is drawn where the crystal is
    half_width = np.pi * np.diff(boxes.sector_edges)[sector]
    assert (np.arccos(np.clip(x * towards[:, 0] + y * towards[:, 1], -1, 1)) < half_width + 1e-9).all()


def test_a_block_starts_half_a_crystal_before_its_first_crystals_centre():
    boxes = build_boxes(geometry(64, 8, (4, 2)))
    for part in (-0.45, 0.45):
        psi = 2 * np.pi * (np.arange(64) + part) / 64
        np.testing.assert_array_equal(boxes.sector_of(np.arctan2(-np.cos(psi), np.sin(psi))), np.arange(64) // 4)


def test_any_angle_and_z_has_a_box():
    boxes = build_boxes(geometry(tilt=0.1))
    sectors = boxes.sector_of(np.linspace(-20, 20, 10001))
    assert sectors.min() == 0 and sectors.max() == boxes.sectors - 1
    assert list(boxes.cell_of(np.array([-1e6, -20.1, 19.9, 1e6]))) == [0, 0, boxes.cells - 1, boxes.cells - 1]


def test_boxes_cover_the_length_and_touch_the_ring():
    boxes = build_boxes(geometry(rings=8, spacing=5.0))
    assert boxes.cell_edges[0] == -20 and boxes.cell_edges[-1] == 20
    middle = boxes.inner.mean(axis=1)
    np.testing.assert_allclose(np.hypot(middle[:, 0], middle[:, 1]), 100)
    middle = boxes.outer.mean(axis=1)
    np.testing.assert_allclose(np.hypot(middle[:, 0], middle[:, 1]), 100 * (1 + DEPTH))
    assert boxes.extent == pytest.approx(np.linalg.norm(boxes.outer, axis=-1).max())
