# SPDX-License-Identifier: Apache-2.0
"""``ScannerGeometry`` against STIR's own forward projector. Runs only where ``stir`` is importable.

A point source is forward projected. In every view, the LOR that the geometry puts at the mean position
of its counts must pass through the point: this pins the formula, its signs and the TOF direction."""
import math
import pathlib
import subprocess
import sys
import types

import numpy as np
import pytest

stir = pytest.importorskip("stir")

from pet_projection_data_visualization.model import CYLINDRICAL_ONLY, ScannerGeometry  # noqa: E402
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway  # noqa: E402

SRC = pathlib.Path(__file__).resolve().parents[2] / "src"


def make_projdata(name: str, max_ring_difference: int, view_mash: int, num_tangential: int, tof_mash: int = 0):
    scanner = stir.Scanner.get_scanner_from_name(name)
    args = [scanner, 1, max_ring_difference, scanner.get_num_detectors_per_ring() // 2 // view_mash,
            num_tangential, False]
    info = stir.ProjDataInfo.construct_proj_data_info(*args, *([tof_mash] if tof_mash else []))
    exam = stir.ExamInfo(stir.ImagingModality(stir.ImagingModality.PT))
    return stir.ProjDataInMemory(exam, info), info


def project_point(pd, info) -> tuple[float, float, float]:
    """Forward project one voxel into ``pd``; returns its centre, with z from the scanner centre.
    It is far from the axis, so that in most views a TOF bin other than the central one sees it."""
    image = stir.FloatVoxelsOnCartesianGrid(info, 1.0)
    image.fill(0.0)
    size, last = image.get_voxel_size(), image.get_max_indices()
    index = stir.Int3BasicCoordinate((last[1] // 2, round(150 / size[2]), round(100 / size[3])))     # z, y, x
    image[index] = 1.0
    where = image.get_physical_coordinates_for_indices(index)
    projector = stir.ForwardProjectorByBinUsingProjMatrixByBin(stir.ProjMatrixByBinUsingRayTracing())
    projector.set_up(info, image)
    projector.set_input(image)
    projector.forward_project(pd)
    scanner = info.get_scanner()
    first_ring = -(scanner.get_num_rings() - 1) * scanner.get_ring_spacing() / 2
    return where[3], where[2], where[1] + first_ring


@pytest.mark.parametrize("name, max_ring_difference, tof_mash", [("Siemens mMR", 10, 0), ("Discovery 690", 6, 5)],
                         ids=["mMR", "D690"])
def test_forward_projected_point_lies_on_the_predicted_lor(name, max_ring_difference, tof_mash):
    pd, info = make_projdata(name, max_ring_difference, 12, 201, tof_mash)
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
        for i, counts in enumerate(sum(by_tof)):                           # (axial, tangential), view by view
            assert counts.sum() > 0
            phi, view = g.phi[i], lay.min_view + i
            mean_s = (counts.sum(axis=0) * s).sum() / counts.sum()
            mean_m = (counts.sum(axis=1) * np.array(g.m[segment])).sum() / counts.sum()
            assert mean_s == pytest.approx(x * math.cos(phi) + y * math.sin(phi), abs=bin_size)
            # the LOR of the nearest bin: where it passes the point, its z (moved to the mean m) is the point's z
            tangential = lay.min_tangential + int(np.abs(s - mean_s).argmin())
            axial = g.min_axial[segment]
            a, b = g.lor_ends(segment, view, axial, tangential)
            t = float((np.array([x, y]) - a[:2]) @ (b - a)[:2] / ((b - a)[:2] @ (b - a)[:2]))
            on_lor = a + t * (b - a)
            assert math.hypot(on_lor[0] - x, on_lor[1] - y) < bin_size * 1.5     # nearest bin, not the mean s
            assert on_lor[2] - g.m[segment][0] + mean_m == pytest.approx(z, abs=g.ring_spacing)
            if g.k is not None:
                per_bin = np.array([part[i].sum() for part in by_tof])
                mean_k = (per_bin * np.array(g.k)).sum() / per_bin.sum()
                assert -mean_k == pytest.approx(-x * math.sin(phi) + y * math.cos(phi), abs=half_tof)
                part = g.tof_part(segment, view, axial, tangential, lay.min_tof + int(per_bin.argmax()))
                inside = float((on_lor - part[0]) @ (part[1] - part[0]) / ((part[1] - part[0]) @ (part[1] - part[0])))
                assert -0.25 < inside < 1.25                      # near an edge the next TOF bin can win
            checked += 1
    assert checked == 3 * len(g.phi)


def test_blocks_scanner_gives_the_cylindrical_only_note():
    # STIR 6.5's Python bindings cannot make projection data for this scanner, so only the scanner is swapped in
    scanner = stir.Scanner.get_scanner_from_name("SAFIRDualRingPrototype")
    handle = SwigStirGateway(stir_module=stir).wrap(make_projdata("Siemens mMR", 1, 8, 21)[0])
    handle._pd = types.SimpleNamespace(
        get_proj_data_info=lambda: types.SimpleNamespace(get_scanner=lambda: scanner))
    assert handle.geometry() == CYLINDRICAL_ONLY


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
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr[-2000:]
    assert "note: No scanner geometry in this data" in done.stdout
