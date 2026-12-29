# SPDX-License-Identifier: Apache-2.0
"""What the 3D scanner view draws for each slice type."""

import dataclasses
import itertools
from collections.abc import Sequence

import numpy as np
import pytest

from helpers import need
from pet_projection_data_visualization.model import Selection, SliceMode, TofMode
from pet_projection_data_visualization.viewmodel import scanner_scene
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
    first = g.min_axial[sel.segment]
    ranges: dict[str, Sequence[int]] = {
        "axial": range(first, first + len(g.m[sel.segment])),
        "view": range(g.min_view, g.min_view + len(g.phi)),
        "tangential": range(g.min_tangential, g.min_tangential + len(g.s)),
    }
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
    arcs = lines(scene_of(SMALL, select(SliceMode.TANGENTIAL)), Role.OUTLINE)
    assert len({a[0, 2] for a in arcs}) == 5  # spread along the axis
    assert direction(arc(3)) @ direction(arc(-3)) == pytest.approx(-1)


def test_tangential_slice_through_the_axis_has_only_fans():
    scene = scene_of(SMALL, select(SliceMode.TANGENTIAL, tangential=0))
    assert not lines(scene, Role.OUTLINE) and lines(scene, Role.LOR)


def test_viewgram_lors_are_split_at_the_panel():
    scene = scene_of(SMALL, select(SliceMode.VIEWGRAM, 1))
    panel = need(scene.panel)
    assert len(scene.lines) == 2 * 5 * 3
    for line in scene.lines:
        away = (line.points - panel.corners[0]) @ panel.normal
        assert np.abs(away).min() == pytest.approx(0, abs=1e-9)  # one end on the panel
        assert np.sign(away[np.abs(away).argmax()]) == line.side


UNEVEN = tuple(100 * np.sin(np.arange(-25, 26) * np.pi / 101))


@pytest.mark.parametrize("s", [UNEVEN, UNEVEN[::-1], (-10.0, 10.0), (0.0,)], ids=["uneven", "falling", "two", "one"])
def test_the_marker_crosses_the_panel_at_its_own_pixel(s):
    g = geometry(s=s)
    boxes = build_boxes(g)
    for i, axial in itertools.product(range(len(s)), range(len(g.m[1]))):
        lor = {"segment": 1, "view": 5, "axial": axial, "tangential": g.min_tangential + i}
        scene = build_scene(g, boxes, select(SliceMode.VIEWGRAM, 1), lor)
        ((a, b),) = lines(scene, Role.MARKER)
        panel = need(scene.panel)
        origin, x, y = panel.corners[0], panel.corners[1] - panel.corners[0], panel.corners[3] - panel.corners[0]
        t = (origin - a) @ panel.normal / ((b - a) @ panel.normal)
        crossing = a + t * (b - a) - origin
        column = int(crossing @ x / (x @ x) * len(panel.columns))
        row = int(crossing @ y / (y @ y) * len(panel.rows))
        assert (panel.rows[row], panel.columns[column]) == (axial, i)


def test_a_frozen_lor_of_another_segment_keeps_its_place():
    lor = {"segment": -1, "view": 9, "axial": 1, "tangential": -4}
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
    lit = np.any(build_scene(few, boxes, sel, None).lit.reshape(boxes.sectors, -1), axis=1)
    assert np.count_nonzero(np.diff(np.append(lit, lit[0]).astype(int))) <= 2  # one unbroken run
    assert lit.sum() >= 0.7 * build_scene(many, boxes, sel, None).lit.reshape(boxes.sectors, -1).any(axis=1).sum()


def test_total_body_scanner_builds():
    g = total_body()
    for mode in SliceMode:
        assert scene_of(g, select(mode, 1)).lit.any()


LOR = {"segment": 1, "view": 5, "axial": 2, "tangential": 3}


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


# ---- found by review ----------------------------------------------------------------------------------
@pytest.mark.parametrize("mode", list(SliceMode))
def test_bin_numbers_need_not_start_at_zero(mode):
    shifted = geometry(min_view=10, min_axial=20)
    a = scene_of(SMALL, select(mode, 1), LOR)
    b = scene_of(shifted, select(mode, 1, axial=22, view=15), {**LOR, "axial": 22, "view": 15})
    np.testing.assert_array_equal(a.lit, b.lit)
    for one, two in zip(a.lines, b.lines, strict=True):
        np.testing.assert_array_equal(one.points, two.points)


@pytest.mark.parametrize("segment", [-1, 1])
def test_the_sample_lors_of_an_oblique_sinogram_end_on_its_arcs(segment):
    scene = scene_of(SMALL, select(SliceMode.SINOGRAM, segment))
    arcs, lors = np.concatenate(lines(scene, Role.OUTLINE)), lines(scene, Role.LOR)
    ends = np.concatenate(lors)
    assert np.linalg.norm(ends[:, None] - arcs[None], axis=-1).min(axis=1).max() < 100 * np.radians(4)
    assert all(lor[0, 2] != lor[1, 2] for lor in lors)


@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", [-1, 0, 1])
def test_every_box_a_merged_ring_pair_ends_on_is_lit(mode, segment):
    g = geometry(rings=16, crystals=(4, 1), spread=3)
    boxes = build_boxes(g)
    assert boxes.cells == 16
    for axial in range(len(g.m[segment])):
        sel = select(mode, segment, axial=axial)
        rows = build_scene(g, boxes, sel, None).lit.reshape(boxes.sectors, 16).any(axis=0)
        expected = set()
        for m in [g.m[segment][axial]] if mode is SliceMode.SINOGRAM else g.m[segment]:
            for a, b in itertools.product(range(16), range(16)):
                if abs((a + b) / 2 - 7.5 - m / g.ring_spacing) < 1e-6 and abs(b - a - 2 * segment) <= 3:
                    expected |= {a, b}
        assert set(np.flatnonzero(rows)) == expected


@pytest.mark.parametrize("segment", [-1, 1])
def test_merged_rings_are_lit_at_their_own_end_of_the_lors(segment):
    """In view 0 the LORs run along y, from ring a at the bottom to ring b at the top."""
    g = geometry(rings=16, crystals=(4, 1), spread=0)
    boxes = build_boxes(g)
    lit = build_scene(g, boxes, select(SliceMode.VIEWGRAM, segment, view=0), None).lit.reshape(boxes.sectors, 16)
    bottom, top = (lit[boxes.sector_of(np.array([angle]))[0]] for angle in (-np.pi / 2, np.pi / 2))
    first, last = (0, 2) if segment > 0 else (2, 0)
    np.testing.assert_array_equal(np.flatnonzero(bottom), np.arange(first, 16 - last))
    np.testing.assert_array_equal(np.flatnonzero(top), np.arange(last, 16 - first))


@pytest.mark.parametrize("segment", [-1, 0, 1])
@pytest.mark.parametrize("mode", list(SliceMode))
def test_every_box_a_merged_view_ends_on_is_lit(mode, segment):
    single = np.pi / 32
    boxes_of_one_detector = {"crystals": (1, 2)}
    every, merged = (
        geometry(**boxes_of_one_detector),
        geometry(**boxes_of_one_detector, views=4, phi0=3.5 * single),  # each the average of 8
    )
    if mode is SliceMode.VIEWGRAM:
        for view in range(4):
            parts = [scene_of(every, select(mode, segment, view=8 * view + i)).lit for i in range(8)]
            np.testing.assert_array_equal(scene_of(merged, select(mode, segment, view=view)).lit, np.any(parts, axis=0))
    else:
        lit = scene_of(merged, select(mode, segment, view=0)).lit
        np.testing.assert_array_equal(lit, scene_of(every, select(mode, segment)).lit)


def test_a_position_between_two_rings_lights_both():
    g = dataclasses.replace(geometry(rings=2, crystals=(4, 1), segments=0), m={0: (0.0,)}, min_axial={0: 0})
    boxes = build_boxes(g)
    assert boxes.cells == 2 and scene_of(g, select(SliceMode.SINOGRAM, axial=0)).lit.all()


def test_lines_stay_on_the_scanner_when_the_average_ends_beyond_it():
    g = dataclasses.replace(SMALL, h={-1: -9.0, 0: 0.0, 1: 9.0})  # axial 0 of segment 1: -12.5 - 9 < -20
    for mode in SliceMode:
        scene = scene_of(g, select(mode, 1, axial=0), {"segment": 1, "view": 0, "axial": 0, "tangential": 0})
        assert max(np.abs(line.points[:, 2]).max() for line in scene.lines) == g.axial_length / 2


BEYOND = tuple(np.linspace(-150, 150, 31))  # 10 apart; 21 of them, or 19 without the edges, are inside


@pytest.mark.parametrize("mode", list(SliceMode))
@pytest.mark.parametrize("segment", [0, 1])
def test_bins_outside_the_ring_are_left_out(mode, segment):
    wide, narrow = geometry(s=BEYOND), geometry(s=BEYOND[6:-6])
    a, b = (scene_of(g, select(mode, segment)) for g in (wide, narrow))
    np.testing.assert_array_equal(a.lit, b.lit)
    for one, two in zip(a.lines, b.lines, strict=True):
        np.testing.assert_allclose(one.points, two.points)
    if a.panel is not None:
        other = need(b.panel)
        np.testing.assert_allclose(a.panel.corners, other.corners)
        assert [BEYOND[i] for i in a.panel.columns] == [BEYOND[6:-6][i] for i in other.columns]


def test_a_tangential_slice_or_lor_outside_the_ring_is_empty():
    g = geometry(s=BEYOND)
    scene = scene_of(g, select(SliceMode.TANGENTIAL, tangential=-15), {**LOR, "tangential": 15})
    assert not scene.lines and not scene.lit.any()


@pytest.mark.parametrize("mode", list(SliceMode))
def test_the_lit_boxes_kept_for_one_scanner_are_not_used_for_another(mode, monkeypatch):
    """The sectors at the ends of the LORs are kept from one slice to the next (docs/UPDATE_SPEED.md)."""
    scanners = [(g, build_boxes(g)) for g in (geometry(), geometry(views=4, phi0=3.5 * np.pi / 32))]
    selections = [select(mode, 0, view=0, axial=axial) for axial in (1, 2)]
    worked_out = 0
    sector_of = type(scanners[0][1]).sector_of

    def counted(boxes, angles):
        nonlocal worked_out
        worked_out += 1
        return sector_of(boxes, angles)

    def lit():
        return [build_scene(g, boxes, sel, None).lit.copy() for g, boxes in scanners for sel in selections]

    def forget():
        monkeypatch.setattr(scanner_scene._SectorsKept, "key", None)
        monkeypatch.setattr(scanner_scene._SectorsKept, "sectors", None)

    expected = []
    for g, boxes in scanners:  # each answer worked out with nothing kept
        for sel in selections:
            forget()
            expected.append(build_scene(g, boxes, sel, None).lit.copy())
    forget()
    for _ in range(2):  # the second time with the other scanner's answer kept
        for got, wanted in zip(lit(), expected, strict=True):
            np.testing.assert_array_equal(got, wanted)
    monkeypatch.setattr(type(scanners[0][1]), "sector_of", counted)
    g, boxes = scanners[0]
    build_scene(g, boxes, selections[0], None)
    before = worked_out
    build_scene(g, boxes, selections[1 if mode is SliceMode.SINOGRAM else 0], None)
    assert worked_out == before  # the same views and positions: kept


def test_the_lit_boxes_kept_for_one_view_are_not_used_for_another(monkeypatch):
    """A viewgram step asks with the same scanner and other angles."""
    g = geometry()
    boxes = build_boxes(g)
    views = [select(SliceMode.VIEWGRAM, 0, view=view) for view in (0, 3, 0, 5)]
    expected = []
    for sel in views:
        monkeypatch.setattr(scanner_scene._SectorsKept, "key", None)
        monkeypatch.setattr(scanner_scene._SectorsKept, "sectors", None)
        expected.append(build_scene(g, boxes, sel, None).lit.copy())
    assert not np.array_equal(expected[0], expected[1])
    for sel, wanted in zip(views, expected, strict=True):  # each with the answer of the one before kept
        np.testing.assert_array_equal(build_scene(g, boxes, sel, None).lit, wanted)


def test_the_lit_boxes_kept_for_some_positions_are_not_used_for_others(monkeypatch):
    """A tangential step asks with the same scanner and views, and another position."""
    g = geometry(crystals=(1, 2))  # a box per detector: with wider ones every position lights them all
    boxes = build_boxes(g)
    slices = [select(SliceMode.TANGENTIAL, 0, tangential=tangential) for tangential in (-6, -3, -6, 0)]
    expected = []
    for sel in slices:
        monkeypatch.setattr(scanner_scene._SectorsKept, "key", None)
        monkeypatch.setattr(scanner_scene._SectorsKept, "sectors", None)
        expected.append(build_scene(g, boxes, sel, None).lit.copy())
    assert not np.array_equal(expected[0], expected[1])
    for sel, wanted in zip(slices, expected, strict=True):
        np.testing.assert_array_equal(build_scene(g, boxes, sel, None).lit, wanted)
