# SPDX-License-Identifier: Apache-2.0
"""What the 3D scanner view draws for each slice type."""
import dataclasses
import itertools

import numpy as np
import pytest

from pet_projection_data_visualization.model import Selection, SliceMode, TofMode
from pet_projection_data_visualization.viewmodel.scanner_boxes import build_boxes
from pet_projection_data_visualization.viewmodel.scanner_scene import RING_REACH, Role, build_scene
from scanner_geometries import geometry, total_body

SMALL = geometry()


def select(mode, segment=0, axial=2, view=5, tangential=3):
    return Selection(segment, axial, view, tangential, 0, slice_mode=mode)


def scene_of(g, sel, lor=None):
    return build_scene(g, build_boxes(g), sel, lor)


def lines(scene, role):
    return [line.points for line in scene.lines if line.role is role]


def lors_of(g, sel):
    """The two ends of every LOR of the slice, one bin at a time."""
    ranges = dict(axial=range(len(g.m[sel.segment])), view=range(len(g.phi)),
                  tangential=range(g.min_tangential, g.min_tangential + len(g.s)))
    fixed = sel.slice_mode.fixed_dimension
    ranges[fixed] = [sel.get(fixed)]
    for view, axial, tangential in itertools.product(ranges["view"], ranges["axial"], ranges["tangential"]):
        yield g.lor_ends(sel.segment, view, axial, tangential)


@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", [-1, 0, 1])
@pytest.mark.parametrize("g", [geometry(), geometry(tilt=0.2, phi0=-0.07, views=180)], ids=["plain", "tilted"])
def test_lit_boxes_are_exactly_those_the_lors_end_on(g, mode, segment):
    boxes = build_boxes(g)
    sel = select(mode, segment)
    ends = np.concatenate(list(lors_of(g, sel)))
    sectors = boxes.sector_of(np.arctan2(ends[:, 1], ends[:, 0]))
    expected = np.zeros(len(boxes), bool)
    for dz in (-RING_REACH, RING_REACH):
        expected[sectors * boxes.cells + boxes.cell_of(ends[:, 2] + dz * g.ring_spacing)] = True
    np.testing.assert_array_equal(build_scene(g, boxes, sel, None).lit, expected)
    assert expected.any() and (mode is SliceMode.TANGENTIAL or not expected.all())


def test_segment_0_sinogram_is_a_flat_disc():
    scene = scene_of(SMALL, select(SliceMode.SINOGRAM))
    points = np.concatenate([*scene.fills, *(line.points for line in scene.lines)])
    assert set(points[:, 2]) == {SMALL.m[0][2]}
    assert sorted(np.hypot(f[0, 0], f[0, 1]) for f in scene.fills) == pytest.approx([60, 100])


def direction(points):
    middle = points[:, :2].mean(axis=0)
    return middle / np.linalg.norm(middle)


def test_opposite_segments_use_opposite_arcs():
    def far_arc(segment):
        """The arc on the bed side (larger z) of an oblique sinogram."""
        arcs = lines(scene_of(SMALL, select(SliceMode.SINOGRAM, segment)), Role.OUTLINE)
        assert len(arcs) == 2 and arcs[0][0, 2] != arcs[1][0, 2]
        return direction(max(arcs, key=lambda arc: arc[0, 2]))
    assert far_arc(1) @ far_arc(-1) == pytest.approx(-1)


def test_the_arcs_are_where_the_lors_end():
    sel = select(SliceMode.SINOGRAM, 1)
    arcs = np.concatenate(lines(scene_of(SMALL, sel), Role.OUTLINE))
    ends = np.concatenate(list(lors_of(SMALL, sel)))
    nearest = np.linalg.norm(ends[:, None] - arcs[None], axis=-1).min(axis=1)
    assert nearest.max() < 100 * np.radians(4)


def test_opposite_tangential_positions_touch_opposite_halves():
    def arc(tangential):
        return lines(scene_of(SMALL, select(SliceMode.TANGENTIAL, tangential=tangential)), Role.OUTLINE)[0]
    assert np.hypot(*arc(3)[0, :2]) == pytest.approx(30)
    assert direction(arc(3)) @ direction(arc(-3)) == pytest.approx(-1)


def test_tangential_slice_through_the_axis_has_only_fans():
    scene = scene_of(SMALL, select(SliceMode.TANGENTIAL, tangential=0))
    assert not lines(scene, Role.OUTLINE) and lines(scene, Role.LOR)


def test_viewgram_lors_are_split_at_the_panel():
    scene = scene_of(SMALL, select(SliceMode.VIEWGRAM, 1))
    assert scene.panel is not None and len(scene.lines) == 2 * 5 * 3
    for line in scene.lines:
        away = (line.points - scene.panel.corners[0]) @ scene.panel.normal
        assert sorted(np.abs(away))[0] == pytest.approx(0, abs=1e-9)       # one end on the panel
        assert np.sign(away[np.abs(away).argmax()]) == line.side


UNEVEN = tuple(100 * np.sin(np.arange(-25, 26) * np.pi / 101))


@pytest.mark.parametrize("s", [UNEVEN, UNEVEN[::-1], (-10.0, 10.0), (0.0,)], ids=["uneven", "falling", "two", "one"])
def test_the_marker_crosses_the_panel_at_its_own_pixel(s):
    g = geometry(s=s)
    boxes = build_boxes(g)
    for i, axial in itertools.product(range(len(s)), range(len(g.m[1]))):
        lor = dict(segment=1, view=5, axial=axial, tangential=g.min_tangential + i)
        scene = build_scene(g, boxes, select(SliceMode.VIEWGRAM, 1), lor)
        (a, b), = lines(scene, Role.MARKER)
        panel = scene.panel
        origin, x, y = panel.corners[0], panel.corners[1] - panel.corners[0], panel.corners[3] - panel.corners[0]
        t = (origin - a) @ panel.normal / ((b - a) @ panel.normal)
        crossing = a + t * (b - a) - origin
        column = int(crossing @ x / (x @ x) * len(panel.columns))
        row = int(crossing @ y / (y @ y) * len(panel.rows))
        assert (panel.rows[row], panel.columns[column]) == (axial, i)


def test_a_frozen_lor_of_another_segment_keeps_its_place():
    lor = dict(segment=-1, view=9, axial=1, tangential=-4)
    for mode in SliceMode:
        (marker,) = lines(scene_of(SMALL, select(mode, 1), lor), Role.MARKER)
        np.testing.assert_array_equal(marker, SMALL.lor_ends(-1, 9, 1, -4))


@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", [0, 1])
def test_a_single_view_tangential_or_axial_position_still_builds(mode, segment):
    g = geometry(rings=3, crystals=(4, 1), views=1, s=(0.0,))
    scene = scene_of(g, select(mode, segment, axial=0, view=0, tangential=0))
    assert scene.lit.any() and all(np.isfinite(line.points).all() for line in scene.lines)


def test_mashed_views_leave_no_gaps_in_a_tangential_slice():
    few, many = geometry(views=4, detectors=512), geometry(views=180, detectors=512)
    sel = select(SliceMode.TANGENTIAL, view=0)
    boxes = build_boxes(few)
    lit = build_scene(few, boxes, sel, None).lit.reshape(boxes.sectors, -1).any(axis=1)
    assert np.count_nonzero(np.diff(np.append(lit, lit[0]).astype(int))) <= 2        # one unbroken run
    assert lit.sum() >= 0.7 * build_scene(many, boxes, sel, None).lit.reshape(boxes.sectors, -1).any(axis=1).sum()


def test_total_body_scanner_builds():
    g = total_body()
    for mode in SliceMode:
        assert scene_of(g, select(mode, 1)).lit.any()


LOR = dict(segment=1, view=5, axial=2, tangential=3)


@pytest.mark.parametrize("mode", list(SliceMode))
def test_one_tof_bin_adds_its_part_of_the_lor(mode):
    parts = []
    for tof in (-1, 0, 1):
        scene = scene_of(SMALL, dataclasses.replace(select(mode, 1), tof=tof), LOR)
        (part,) = lines(scene, Role.TOF)
        np.testing.assert_array_equal(part, SMALL.tof_part(1, 5, 2, 3, tof))
        parts.append(part)
    np.testing.assert_allclose(sorted(p[0, 1] for p in parts)[1:], sorted(p[1, 1] for p in parts)[:-1])  # no gaps


@pytest.mark.parametrize("tof_mode", [TofMode.SUM, TofMode.MEAN, TofMode.MAX])
def test_no_tof_part_for_sum_mean_or_max(tof_mode):
    assert not lines(scene_of(SMALL, dataclasses.replace(select(SliceMode.VIEWGRAM), tof_mode=tof_mode), LOR), Role.TOF)


def test_no_tof_part_without_tof_an_lor_or_when_the_bin_is_outside():
    sel = select(SliceMode.VIEWGRAM)
    assert not lines(scene_of(geometry(k=None), sel, LOR), Role.TOF)
    assert not lines(scene_of(SMALL, sel), Role.TOF)
    outside = geometry(k=(-900.0, 0.0, 900.0))
    assert not lines(scene_of(outside, dataclasses.replace(sel, tof=1), LOR), Role.TOF)
    assert lines(scene_of(outside, dataclasses.replace(sel, tof=1), LOR), Role.MARKER)
