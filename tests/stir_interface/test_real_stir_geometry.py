# SPDX-License-Identifier: Apache-2.0
"""``ScannerGeometry`` against STIR's own forward projector. Runs only where ``stir`` is importable.

A point source is forward projected. In every view, the LOR that the geometry puts at the mean position
of its counts must pass through the point: this pins the formula, its signs and the TOF direction."""

import math
import pathlib
import subprocess
import sys

import numpy as np
import pytest

stir = pytest.importorskip("stir")

from helpers import need  # noqa: E402 - only with stir
from pet_projection_data_visualization.model import (  # noqa: E402 - only with stir
    GeometryNote,
    ScannerGeometry,
    Selection,
    SliceMode,
)
from pet_projection_data_visualization.stir_interface import open_stir_source  # noqa: E402 - only with stir
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway  # noqa: E402 - only with stir
from pet_projection_data_visualization.viewmodel.scanner_boxes import build_boxes  # noqa: E402 - only with stir
from pet_projection_data_visualization.viewmodel.scanner_scene import build_slice  # noqa: E402 - only with stir

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def make_projdata(
    name: str,
    max_ring_difference: int,
    view_mash: int,
    num_tangential: int,
    tof_mash: int = 0,
    arc_corrected: bool = False,
    span: int = 1,
):
    scanner = stir.Scanner.get_scanner_from_name(name)
    args = [
        scanner,
        span,
        max_ring_difference,
        scanner.get_num_detectors_per_ring() // 2 // view_mash,
        num_tangential,
        arc_corrected,
    ]
    info = stir.ProjDataInfo.construct_proj_data_info(*args, *([tof_mash] if tof_mash else []))
    exam = stir.ExamInfo(stir.ImagingModality(stir.ImagingModality.PT))
    return stir.ProjDataInMemory(exam, info), info


def project_point(pd, info) -> tuple[float, float, float]:
    """Forward project one voxel into ``pd``; returns its centre, with z from the scanner centre.
    It is far from the axis, so that in most views a TOF bin other than the central one sees it."""
    image = stir.FloatVoxelsOnCartesianGrid(info, 1.0)
    image.fill(0.0)
    size, last = image.get_voxel_size(), image.get_max_indices()
    index = stir.Int3BasicCoordinate((last[1] // 2, round(150 / size[2]), round(100 / size[3])))  # z, y, x
    image[index] = 1.0
    where = image.get_physical_coordinates_for_indices(index)
    projector = stir.ForwardProjectorByBinUsingProjMatrixByBin(stir.ProjMatrixByBinUsingRayTracing())
    projector.set_up(info, image)
    projector.set_input(image)
    projector.forward_project(pd)
    scanner = info.get_scanner()
    first_ring = -(scanner.get_num_rings() - 1) * scanner.get_ring_spacing() / 2
    return where[3], where[2], where[1] + first_ring


@pytest.mark.parametrize(
    ("name", "max_ring_difference", "tof_mash", "bins", "arc_corrected"),
    [("Siemens mMR", 10, 0, 201, False), ("Siemens mMR", 1, 0, 344, True), ("Discovery 690", 6, 5, 201, False)],
    ids=["mMR", "mMR-arc-corrected", "D690"],
)
def test_forward_projected_point_lies_on_the_predicted_lor(name, max_ring_difference, tof_mash, bins, arc_corrected):
    pd, info = make_projdata(name, max_ring_difference, 12, bins, tof_mash, arc_corrected)
    handle = SwigStirGateway(stir_module=stir).wrap(pd)
    g = handle.geometry()
    assert isinstance(g, ScannerGeometry) and (g.k is not None) == bool(tof_mash)
    x, y, z = project_point(pd, info)
    lay = handle.layout()
    s = np.array(g.s)
    # limits: one tangential bin, one ring, and half a TOF bin
    bin_size, half_tof = float(np.diff(s).max()), abs(g.k[1] - g.k[0]) / 2 if g.k is not None else 0.0
    checked = 0
    for segment in (lay.min_segment, 0, lay.max_segment):
        by_tof = [handle.read_segment(segment, k).astype(float) for k in range(lay.min_tof, lay.max_tof + 1)]
        for i, counts in enumerate(np.sum(by_tof, axis=0)):  # (axial, tangential), view by view
            assert counts.sum() > 0
            phi, view = g.phi[i], lay.min_view + i
            mean_s = (counts.sum(axis=0) * s).sum() / counts.sum()
            mean_m = (counts.sum(axis=1) * np.array(g.m[segment])).sum() / counts.sum()
            assert mean_s == pytest.approx(x * math.cos(phi) + y * math.sin(phi), abs=bin_size)
            # the LOR of the nearest bin: where it passes the point, its z (moved to the mean m) is the point's z
            tangential = lay.min_tangential + int(np.abs(s - mean_s).argmin())
            axial = g.min_axial[segment]
            a, b = need(g.lor_ends(segment, view, axial, tangential))
            t = float((np.array([x, y]) - a[:2]) @ (b - a)[:2] / ((b - a)[:2] @ (b - a)[:2]))
            on_lor = a + t * (b - a)
            assert math.hypot(on_lor[0] - x, on_lor[1] - y) < bin_size * 1.5  # nearest bin, not the mean s
            assert on_lor[2] - g.m[segment][0] + mean_m == pytest.approx(z, abs=g.ring_spacing)
            if g.k is not None:
                per_bin = np.array([part[i].sum() for part in by_tof])
                mean_k = (per_bin * np.array(g.k)).sum() / per_bin.sum()
                assert -mean_k == pytest.approx(-x * math.sin(phi) + y * math.cos(phi), abs=half_tof)
                part = need(g.tof_part(segment, view, axial, tangential, lay.min_tof + int(per_bin.argmax())))
                inside = float((on_lor - part[0]) @ (part[1] - part[0]) / ((part[1] - part[0]) @ (part[1] - part[0])))
                assert -0.25 < inside < 1.25  # near an edge the next TOF bin can win
            checked += 1
    assert checked == 3 * len(g.phi)


BLOCKS_HEADER = """!INTERFILE :=
name of data file := blocks.s
originating system := NeuroLF_15mm
!version of keys := STIR6.0
!GENERAL DATA :=
!GENERAL IMAGE DATA :=
!type of data := PET
imagedata byte order := LITTLEENDIAN
!PET STUDY (General) :=
!PET data type := Emission
applied corrections := {None}
!number format := float
!number of bytes per pixel := 4
number of dimensions := 4
matrix axis label [4] := segment
!matrix size [4] := 1
matrix axis label [3] := view
!matrix size [3] := 128
matrix axis label [2] := axial coordinate
!matrix size [2] := { 48 }
matrix axis label [1] := tangential coordinate
!matrix size [1] := 10
minimum ring difference per segment := { 0 }
maximum ring difference per segment := { 0 }
Scanner parameters :=
Scanner type := NeuroLF_15mm
Number of rings := 48
Number of detectors per ring := 256
Inner ring diameter (cm) := 27.1
Average depth of interaction (cm) := 0.826007
Distance between rings (cm) := 0.3313
Default bin size (cm) := 0.16565
View offset (degrees) := -178.143
Maximum number of non-arc-corrected bins := 180
Default number of arc-corrected bins := 180
Number of blocks per bucket in transaxial direction := 4
Number of blocks per bucket in axial direction := 6
Number of crystals per block in axial direction := 8
Number of crystals per block in transaxial direction := 8
Number of detector layers := 1
Number of crystals per singles unit in axial direction := 1
Number of crystals per singles unit in transaxial direction := 1
Scanner geometry (BlocksOnCylindrical/Cylindrical/Generic) := BlocksOnCylindrical
Distance between crystals in axial direction (cm) := 0.3313
Distance between crystals in transaxial direction (cm) := 0.3313
Distance between blocks in axial direction (cm) := 2.736
Distance between blocks in transaxial direction (cm) := 2.736
End scanner parameters :=
number of time frames := 1
!END OF INTERFILE :=
"""


def test_a_file_from_a_block_scanner_opens_with_the_cylindrical_only_note(tmp_path, caplog):
    """The header is cut down from STIR's own NeuroLF example."""
    (tmp_path / "blocks.hs").write_text(BLOCKS_HEADER, encoding="utf-8")
    np.zeros((48, 128, 10), "<f4").tofile(tmp_path / "blocks.s")
    source = open_stir_source(str(tmp_path / "blocks.hs"), gateway=SwigStirGateway(stir_module=stir))
    assert source.info.geometry is None and source.info.geometry_note == GeometryNote.NOT_CYLINDRICAL
    assert source.get_segment(0, 0).shape == (128, 48, 10)
    assert "Traceback" not in caplog.text


def test_unknown_scanner_does_not_crash():
    """In its own process: STIR can end the whole process for a scanner without detectors."""
    code = f"""
import sys, types
sys.path.insert(0, {str(SRC)!r})
import stir
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway
scanner = stir.Scanner.get_scanner_from_name("no such scanner")
assert scanner.get_num_detectors_per_ring() == 0
known = stir.Scanner.get_scanner_from_name("Siemens mMR")
pd = stir.ProjDataInMemory(stir.ExamInfo(), stir.ProjDataInfo.construct_proj_data_info(known, 1, 1, 63, 21, False))
handle = SwigStirGateway(stir_module=stir).wrap(pd)
handle._pd = types.SimpleNamespace(get_proj_data_info=lambda: types.SimpleNamespace(get_scanner=lambda: scanner))
print("note:", handle.geometry())
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "note: GeometryNote.MISSING" in done.stdout


def test_compressed_data_with_one_axial_position_trimmed_opens_without_geometry():
    """In its own process: STIR's ``get_m`` ends the whole process for such data."""
    code = f"""
import sys
sys.path.insert(0, {str(SRC)!r})
import stir
from pet_projection_data_visualization.stir_interface import open_stir_source
scanner = stir.Scanner.get_scanner_from_name("Siemens mMR")
for segment in (0, 1):
    info = stir.ProjDataInfo.construct_proj_data_info(scanner, 11, 60, 63, 21, False)
    info.set_max_axial_pos_num(info.get_max_axial_pos_num(segment) - 1, segment)
    source = open_stir_source(stir.ProjDataInMemory(stir.ExamInfo(), info))
    print(source.info.geometry, source.info.geometry_note, source.get_segment(segment, 0).shape)
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-2000:]
    note = f"None {GeometryNote.UNREADABLE}"
    assert f"{note} (63, 126, 21)" in done.stdout and f"{note} (63, 114, 21)" in done.stdout


@pytest.mark.parametrize(
    ("name", "span", "max_ring_difference"), [("Siemens mMR", 11, 60), ("Siemens mMR", 1, 3), ("Discovery 690", 2, 23)]
)
def test_axial_positions_and_h_are_stirs_own_for_trimmed_data(name, span, max_ring_difference):
    """Axial positions that start above 0 and no segment 0. STIR's ``get_m`` is safe here: an even number is cut."""
    info = make_projdata(name, max_ring_difference, 63 if "mMR" in name else 72, 11, span=span)[1]
    info.set_min_axial_pos_num(3, 1)
    info.set_max_axial_pos_num(info.get_max_axial_pos_num(1) - 1, 1)
    info.reduce_segment_range(1, 2)
    g = SwigStirGateway(stir_module=stir).wrap(stir.ProjDataInMemory(stir.ExamInfo(), info)).geometry()
    assert isinstance(g, ScannerGeometry)
    assert g.min_axial == {1: 3, 2: 0}
    for segment, m in g.m.items():
        first = g.min_axial[segment]
        assert first + len(m) - 1 == info.get_max_axial_pos_num(segment)
        assert m == pytest.approx([info.get_m(stir.Bin(segment, 0, first + i, 0)) for i in range(len(m))], abs=1e-4)
        half_chord = math.sqrt(g.radius**2 - info.get_s(stir.Bin(segment, 0, first, 0)) ** 2)
        assert g.h[segment] == pytest.approx(info.get_tantheta(stir.Bin(segment, 0, first, 0)) * half_chord)


def test_default_arc_corrected_data_reaches_beyond_the_ring_and_still_has_a_geometry():
    bins = stir.Scanner.get_scanner_from_name("Siemens mMR").get_default_num_arccorrected_bins()
    g = (
        SwigStirGateway(stir_module=stir)
        .wrap(make_projdata("Siemens mMR", 1, 63, bins, arc_corrected=True)[0])
        .geometry()
    )
    assert isinstance(g, ScannerGeometry) and max(g.s) > g.radius
    assert g.lor_ends(0, 0, 0, g.min_tangential) is None


@pytest.mark.parametrize(
    ("name", "span", "max_ring_difference"), [("Siemens mMR", 11, 60), ("Siemens mMR", 1, 3), ("Discovery 690", 2, 23)]
)
def test_merged_rings_are_the_ones_stir_merges(name, span, max_ring_difference):
    pd, info = make_projdata(name, max_ring_difference, 63 if "mMR" in name else 72, 11, span=span)
    g = SwigStirGateway(stir_module=stir).wrap(pd).geometry()
    assert isinstance(g, ScannerGeometry)
    # not a skip: CI would pass without this test if STIR renamed the methods. STIR 6.3 has none and fails here
    assert g.ring_differences is not None, "STIR does not tell the ring differences of opened data"
    expected: dict[tuple[int, int], set[tuple[int, int]]] = {}
    for a in range(g.num_rings):  # which bin STIR puts a coincidence of two rings in
        for b in range(g.num_rings):
            pair = stir.DetectionPositionPair(
                stir.DetectionPosition(0, a, 0), stir.DetectionPosition(g.detectors_per_ring // 2, b, 0)
            )
            where = stir.Bin()
            if info.get_bin_for_det_pos_pair(where, pair).succeeded():
                expected.setdefault((where.segment_num, where.axial_pos_num), set()).add((min(a, b), max(a, b)))
    assert expected.keys() == {(seg, g.min_axial[seg] + i) for seg, row in g.m.items() for i in range(len(row))}
    for (segment, axial), rings in expected.items():
        first, last = (
            np.rint(z / g.ring_spacing + (g.num_rings - 1) / 2).astype(int)
            for z in need(g.ring_z(segment, np.array([g.m[segment][axial - g.min_axial[segment]]])))
        )
        assert {(min(a, b), max(a, b)) for a, b in zip(first.tolist(), last.tolist(), strict=True)} == rings
        assert np.mean(last - first) * g.h[segment] >= 0


@pytest.mark.parametrize("ring_difference", [10, -10])
def test_the_lit_boxes_are_the_ones_stirs_detector_pairs_are_in(ring_difference):
    pd, info = make_projdata("Siemens mMR", 10, 1, 344)
    source = open_stir_source(pd)
    g = need(source.info.geometry)
    boxes, n, rings = build_boxes(g), g.detectors_per_ring, np.arange(g.num_rings)
    sector = boxes.sector_of(g.tilt + 2 * np.pi * np.arange(n) / n - np.pi / 2)
    cell = boxes.cell_of(np.array([(r - (g.num_rings - 1) / 2) * g.ring_spacing for r in rings]))
    ring = 30
    # (view, tangential, detector in ``ring``, the other one) of the bins of one segment and axial position
    found, where = [], None
    for a, b in np.ndindex(n, n):
        if not n // 2 - 180 < (b - a) % n < n // 2 + 180:
            continue  # beyond the tangential positions; and STIR's answer for a detector with itself is random
        a_bin = stir.Bin()
        pair = stir.DetectionPositionPair(
            stir.DetectionPosition(a, ring, 0), stir.DetectionPosition(b, ring + ring_difference, 0)
        )
        if info.get_bin_for_det_pos_pair(a_bin, pair).succeeded() and a_bin.segment_num == 10:
            where = a_bin.axial_pos_num
            found.append((a_bin.view_num, a_bin.tangential_pos_num, a, b))
    bins = np.array([f for f in found if g.min_tangential <= f[1] < g.min_tangential + len(g.s)])
    base = Selection.initial(source.info).with_value(source.info, "segment", 10)

    def expected(chosen, rings_a, rings_b):
        lit = np.zeros((boxes.sectors, boxes.cells), dtype=bool)
        lit[np.ix_(np.unique(sector[chosen[:, 2]]), np.unique(cell[rings_a]))] = True
        lit[np.ix_(np.unique(sector[chosen[:, 3]]), np.unique(cell[rings_b]))] = True
        return lit.ravel()

    first = rings[max(0, -ring_difference) : len(rings) - max(0, ring_difference)]
    for column, dimension, mode in ((0, "view", SliceMode.VIEWGRAM), (1, "tangential", SliceMode.TANGENTIAL)):
        for value in np.unique(bins[:, column]):
            sel = base.with_slice_mode(mode).with_value(source.info, dimension, int(value))
            lit = expected(bins[bins[:, column] == value], first, first + ring_difference)
            np.testing.assert_array_equal(build_slice(g, boxes, sel).lit, lit, err_msg=f"{dimension} {value}")
    sel = base.with_slice_mode(SliceMode.SINOGRAM).with_value(source.info, "axial", need(where))
    np.testing.assert_array_equal(
        build_slice(g, boxes, sel).lit, expected(bins, np.array([ring]), np.array([ring + ring_difference]))
    )
