# SPDX-License-Identifier: Apache-2.0
"""``SwigProjData.geometry`` against a fake ``stir``. test_real_stir_geometry.py checks the real numbers."""

import numpy as np
import pytest

from fakes import FakeProjData, FakeProjDataInfo, FakeScanner, make_fake_stir
from helpers import need
from pet_projection_data_visualization.model import GeometryNote, ScannerGeometry
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway


def source(pd):
    return open_stir_source(pd, gateway=SwigStirGateway(stir_module=make_fake_stir(pd)))


def geometry(**scanner) -> ScannerGeometry:
    g = source(FakeProjData(scanner=FakeScanner(**scanner))).info.geometry
    assert g is not None
    return g


def test_the_scanner_is_read():
    g = geometry()
    assert (g.radius, g.ring_spacing, g.num_rings, g.detectors_per_ring) == (100, 5, 4, 32)
    assert g.tilt == 0.1 and g.crystals_per_block == (4, 2) and not g.invented


def test_tables_have_one_entry_per_bin_and_the_right_values():
    g = geometry()
    np.testing.assert_allclose(g.phi, 0.1 + np.arange(4) * np.pi / 4)
    assert (g.min_view, g.min_tangential, g.min_tof) == (0, -3, -1)
    assert g.s == (-57, -37, -17, 3, 23, 43)
    assert g.min_axial == {-1: 0, 0: 0, 1: 0}
    assert g.m == {-1: (-5, 0, 5), 0: (-7.5, -2.5, 2.5, 7.5), 1: (-5, 0, 5)}
    assert g.k == (-40, 0, 40)


class TrimmedProjData(FakeProjData):
    """Without segments -1 and 0, and with axial positions 3 to 5 in segment 1."""

    def get_min_segment_num(self):
        return 1

    def get_min_axial_pos_num(self, segment):
        assert segment == 1, "not in this data"
        return 3

    def get_max_axial_pos_num(self, segment):
        return 5


def test_data_without_segment_0_and_with_axial_positions_from_3(monkeypatch):
    def at_a_bin_that_exists(method):
        def checked(self, b):
            assert b.segment == 1 and 3 <= b.axial <= 5
            return method(self, b)

        return checked

    fake = FakeProjDataInfo
    monkeypatch.setattr(fake, "get_phi", at_a_bin_that_exists(fake.get_phi))
    monkeypatch.setattr(fake, "get_s", at_a_bin_that_exists(fake.get_s))
    monkeypatch.setattr(fake, "get_sampling_in_m", at_a_bin_that_exists(fake.get_sampling_in_m))
    monkeypatch.setattr(fake, "get_tantheta", at_a_bin_that_exists(fake.get_tantheta))
    monkeypatch.setattr(fake, "get_k", at_a_bin_that_exists(fake.get_k))
    g = need(source(TrimmedProjData(scanner=FakeScanner())).info.geometry)
    assert g.min_axial == {1: 3} and g.m == {1: (-5, 0, 5)} and g.h == pytest.approx({1: 10})


@pytest.mark.parametrize("method", ["get_max_view_num", "get_max_tangential_pos_num"])
def test_a_header_with_far_too_many_bins_is_not_read_bin_by_bin(method, monkeypatch, caplog):
    asked = []

    def ask(self, b):
        asked.append(b)
        raise RuntimeError("one is enough")

    monkeypatch.setattr(FakeProjData, method, lambda self: 2**31 - 2)
    for tof_limit in ("get_min_tof_pos_num", "get_max_tof_pos_num"):  # TOF data of this size is refused
        monkeypatch.setattr(FakeProjData, tof_limit, lambda self: 0)
    monkeypatch.setattr(FakeProjDataInfo, "get_s", ask)
    monkeypatch.setattr(FakeProjDataInfo, "get_phi", ask)
    info = source(FakeProjData(scanner=FakeScanner())).info
    assert info.geometry is None and info.geometry_note == GeometryNote.UNREADABLE
    assert not asked and not caplog.records  # refused before the first bin, not by a failure


class ProjDataInfoBlocksOnCylindricalNoArcCorr:
    """Named as in STIR 6.5, where Python cannot ask it for its scanner."""


class ProjDataInfoGenericNoArcCorr:
    """Like the one above."""


@pytest.mark.parametrize("info_type", [ProjDataInfoBlocksOnCylindricalNoArcCorr, ProjDataInfoGenericNoArcCorr])
def test_other_scanner_types_are_known_by_the_type_of_their_info(info_type, monkeypatch):
    pd = FakeProjData(scanner=FakeScanner())
    monkeypatch.setattr(pd, "get_proj_data_info", info_type)
    info = source(pd).info
    assert info.geometry is None and info.geometry_note == GeometryNote.NOT_CYLINDRICAL


def test_compressed_data_off_the_rings_opens_without_geometry(monkeypatch):
    """Two axial positions for each ring: segment 0 with 4 of them cannot be centred on the 4 rings."""
    monkeypatch.setattr(FakeProjDataInfo, "SAMPLING", 2.5)
    info = source(FakeProjData(scanner=FakeScanner())).info
    assert info.geometry is None and info.geometry_note == GeometryNote.UNREADABLE


def test_h_is_half_the_axial_distance_between_the_detectors():
    assert geometry().h == pytest.approx({-1: -10, 0: 0, 1: 10})  # read at s = 3, not at s = 0


def test_non_tof_data_has_no_tof_positions(monkeypatch):
    pd = FakeProjData(scanner=FakeScanner())
    monkeypatch.setattr(pd, "get_min_tof_pos_num", lambda: 0)
    monkeypatch.setattr(pd, "get_max_tof_pos_num", lambda: 0)
    assert need(source(pd).info.geometry).k is None


@pytest.mark.parametrize(
    ("scanner", "note"),
    [
        (None, GeometryNote.UNREADABLE),  # no get_proj_data_info at all
        ({"detectors": 0}, GeometryNote.MISSING),
        ({"rings": 0}, GeometryNote.MISSING),
        ({"radius": 0.0}, GeometryNote.MISSING),
        ({"spacing": 0.0}, GeometryNote.MISSING),
        ({"radius": float("nan")}, GeometryNote.UNREADABLE),
        ({"radius": 2.0}, GeometryNote.UNREADABLE),  # every tangential position is outside the ring
        ({"kind": "BlocksOnCylindrical"}, GeometryNote.NOT_CYLINDRICAL),
        ({"kind": "Generic"}, GeometryNote.NOT_CYLINDRICAL),
    ],
)
def test_a_file_without_usable_geometry_still_opens(scanner, note):
    src = source(FakeProjData(scanner=None if scanner is None else FakeScanner(**scanner)))
    assert src.info.geometry is None and src.info.geometry_note == note
    assert src.get_segment(0, 0).shape == (4, 4, 6)


@pytest.mark.parametrize("method", ["get_phi", "get_s", "get_sampling_in_m", "get_tantheta", "get_k"])
def test_a_failing_stir_call_only_costs_the_geometry_and_is_logged(method, monkeypatch, caplog):
    def fail(self, b):
        raise RuntimeError("not in this version")

    monkeypatch.setattr(FakeProjDataInfo, method, fail)
    info = source(FakeProjData(scanner=FakeScanner())).info
    assert info.geometry is None and info.geometry_note == GeometryNote.UNREADABLE
    assert "not in this version" in caplog.text


def test_an_old_stir_without_get_scanner_geometry_counts_as_cylindrical():
    assert geometry(kind=None).radius == 100


def test_missing_crystal_counts_become_zero():
    assert geometry(crystals=None).crystals_per_block == (0, 0)


def test_bins_outside_the_ring_do_not_cost_the_geometry():
    g = geometry(radius=30.0)  # s from -37 to 43
    assert g.lor_ends(0, 0, 0, 2) is None and g.lor_ends(0, 0, 0, 0) is not None


@pytest.mark.parametrize("sign", [1, -1])
def test_ring_differences_are_read_with_the_sign_of_h(sign, monkeypatch):
    monkeypatch.setattr(FakeProjDataInfo, "get_min_ring_difference", lambda self, seg: 2 * sign * seg - 1)
    monkeypatch.setattr(FakeProjDataInfo, "get_max_ring_difference", lambda self, seg: 2 * sign * seg + 1)
    assert geometry().ring_differences == {-1: (-3, -1), 0: (-1, 1), 1: (1, 3)}


def test_a_stir_without_ring_differences_still_gives_the_geometry(monkeypatch):
    monkeypatch.delattr(FakeProjDataInfo, "get_min_ring_difference")
    assert geometry().ring_differences is None
