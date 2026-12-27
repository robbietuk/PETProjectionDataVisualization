# SPDX-License-Identifier: Apache-2.0
"""``ScannerGeometry``: where a bin's line of response runs, in mm (see the class for the formula)."""

from typing import Any

import numpy as np
import pytest

from helpers import need
from pet_projection_data_visualization.model import ScannerGeometry


def ring(**changes) -> ScannerGeometry:
    """A small ring: radius 100, 4 views, 3 tangential and 3 axial positions, segments -1..1, 3 TOF bins."""
    args: dict[str, Any] = {
        "radius": 100.0,
        "ring_spacing": 5.0,
        "num_rings": 4,
        "detectors_per_ring": 32,
        "tilt": 0.0,
        "crystals_per_block": (4, 2),
        "min_view": 0,
        "phi": tuple(i * np.pi / 4 for i in range(4)),
        "min_tangential": -1,
        "s": (-60.0, 0.0, 60.0),
        "min_axial": {-1: 0, 0: 0, 1: 0},
        "m": dict.fromkeys((-1, 0, 1), (-5.0, 0.0, 5.0)),
        "h": {-1: -10.0, 0: 0.0, 1: 10.0},
        "min_tof": -1,
        "k": (-40.0, 0.0, 40.0),
    }
    args.update(changes)
    return ScannerGeometry(**args)


def test_lor_ends_follow_the_formula():
    a, b = need(ring().lor_ends(1, 0, 2, 1))  # phi 0, s 60, m 5, h 10, so U = 80
    np.testing.assert_allclose(a, (60, -80, -5), atol=1e-9)
    np.testing.assert_allclose(b, (60, 80, 15), atol=1e-9)


def test_lor_ends_lie_on_the_ring_in_every_view():
    g = ring()
    for view in range(4):
        for tangential in (-1, 0, 1):
            ends = need(g.lor_ends(0, view, 1, tangential))
            np.testing.assert_allclose(np.hypot(ends[:, 0], ends[:, 1]), 100)


def test_opposite_segments_tilt_opposite_ways():
    g = ring()
    assert np.diff(need(g.lor_ends(1, 1, 1, 0))[:, 2]) == pytest.approx(20)
    assert np.diff(need(g.lor_ends(-1, 1, 1, 0))[:, 2]) == pytest.approx(-20)


def test_a_positive_tof_position_lies_towards_the_first_end():
    part = need(ring().tof_part(0, 0, 1, 0, 1))  # k = 40, bins 40 apart: u from -60 to -20
    assert sorted(part[:, 1]) == pytest.approx([-60, -20])


def test_tof_part_follows_an_oblique_lor():
    g = ring()
    (a, b), part = need(g.lor_ends(1, 2, 1, 1)), need(g.tof_part(1, 2, 1, 1, 1))
    for p in part:  # on the straight line from a to b
        np.testing.assert_allclose(np.cross(p - a, b - a), 0, atol=1e-6)


def test_tof_part_is_clipped_and_can_be_missing():
    assert max(abs(need(ring(k=(-90.0, 0.0, 90.0)).tof_part(0, 0, 1, 0, 1))[:, 1])) == pytest.approx(100)
    assert ring(k=(-300.0, 0.0, 300.0)).tof_part(0, 0, 1, 0, 1) is None
    assert ring(k=None).tof_part(0, 0, 1, 0, 0) is None


def test_falling_k_gives_the_same_parts():
    part = need(ring(k=(40.0, 0.0, -40.0)).tof_part(0, 0, 1, 0, -1))
    assert sorted(part[:, 1]) == pytest.approx([-60, -20])


def test_bins_are_looked_up_by_number_and_do_not_wrap():
    g = ring(min_axial={-1: 1, 0: 1, 1: 1})
    assert need(g.lor_ends(0, 0, 1, 0))[0, 2] == -5
    for bad in ((0, 0, 0, 0), (0, 0, 4, 0), (0, -1, 1, 0), (0, 4, 1, 0), (0, 0, 1, 2), (0, 0, 1, -2), (5, 0, 1, 0)):
        with pytest.raises((KeyError, IndexError)):
            g.lor_ends(*bad)
    with pytest.raises(IndexError):
        g.tof_part(0, 0, 1, 0, 2)


def test_axial_length():
    assert ring().axial_length == 20


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"radius": 0.0}, "must be positive"),
        ({"ring_spacing": -1.0}, "must be positive"),
        ({"num_rings": 0}, "must be positive"),
        ({"detectors_per_ring": 0}, "must be positive"),
        ({"s": (-100.0, 100.0, 120.0)}, "outside the detector ring"),
        ({"ring_differences": {0: (0, 0)}}, "same segments as m"),
        ({"phi": (0.0, float("nan"), 1.0, 2.0)}, "not finite"),
        ({"radius": float("inf")}, "not finite"),
        ({"h": {0: 0.0}}, "must have the same segments, at least one"),
        ({"k": (0.0, float("nan"), 1.0)}, "not finite"),
        ({"k": (0.0,)}, "at least two TOF bins"),
        ({"phi": ()}, "at least one entry"),
        ({"m": {-1: (0.0,), 0: (), 1: (0.0,)}}, "at least one entry"),
    ],
)
def test_impossible_geometry_is_refused(change, message):
    with pytest.raises(ValueError, match=message):
        ring(**change)


def test_a_bin_outside_the_ring_has_no_lor():
    g = ring(s=(-100.0, 0.0, 130.0))
    for tangential in (-1, 1):
        assert g.lor_ends(0, 0, 1, tangential) is None and g.tof_part(0, 0, 1, tangential, 0) is None
    assert need(g.lor_ends(0, 0, 1, 0)).shape == (2, 3)


def test_merged_ring_pairs_end_on_whole_rings_inside_the_scanner():
    # 4 rings at z = -7.5, -2.5, 2.5, 7.5; the pairs with ring differences -2..2, 1..3 and -3..-1
    g = ring(ring_differences={-1: (-3, -1), 0: (-2, 2), 1: (1, 3)})
    first, last = need(g.ring_z(0, np.array([-2.5])))  # both rings 1, or 0 and 2
    assert sorted(zip(first, last, strict=True)) == [(-7.5, 2.5), (-2.5, -2.5), (2.5, -7.5)]
    first, last = need(g.ring_z(1, np.array([0.0])))  # rings 1 and 2, or 0 and 3
    assert sorted(zip(first, last, strict=True)) == [(-7.5, 7.5), (-2.5, 2.5)]
    first, last = need(g.ring_z(0, np.array([-7.5, 7.5])))  # at the ends of the scanner no pair is left but one each
    assert sorted(zip(first, last, strict=True)) == [(-7.5, -7.5), (7.5, 7.5)]


def test_rings_are_unknown_without_ring_differences_or_between_rings():
    assert ring().ring_z(0, np.array([0.0])) is None
    rings = ring(ring_differences={-1: (0, 0), 0: (0, 0), 1: (0, 0)})
    assert rings.ring_z(0, np.array([-1.2])) is None and rings.ring_z(0, np.array([0.0])) is None
    assert rings.ring_z(0, np.array([-1.7])) is None  # nearest to ring 1 (z = -2.5), but not on it
