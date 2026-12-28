# SPDX-License-Identifier: Apache-2.0
"""Write a small TOF projection data file (``.hs`` + ``.s``) with the STIR Python bindings.

STIR's recon_test_pack has no TOF file, so the real-STIR tests make one:

    python scripts/make_tof_projdata.py out/tof_small.hs [--scanner "Discovery 690"] [--tof-bins 5]

The scanner comes from STIR's own list (the first TOF-capable one of ``DEFAULT_SCANNERS`` unless
``--scanner`` is given). Views and tangential positions are reduced so the file stays around a megabyte.
Every bin holds its own number (up to 2**24 bins), ``fill_values``, so a test can tell whether a reader mixed up
TOF bins, segments, views, axial or tangential positions.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from types import ModuleType

import numpy as np
import numpy.typing as npt

from pet_projection_data_visualization.stir_interface.swig_gateway import StirObject

# Scanners in STIR's built-in list that carry TOF information (STIR >= 6.0). Tried in this order.
DEFAULT_SCANNERS: tuple[str, ...] = ("Discovery 690", "Discovery MI4", "Discovery MI3", "Discovery 710")


def fill_values(pd: StirObject, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
    """The numbers in segment ``segment``, TOF bin ``tof_bin`` of ``pd``, shape (views, axial, tangential).

    They count through the file from 1, so no two bins hold the same one. That is exact up to 2**24 bins.
    """
    segments = range(int(pd.get_min_segment_num()), int(pd.get_max_segment_num()) + 1)
    axial = {s: int(pd.get_num_axial_poss(s)) for s in segments}
    views, tangential = int(pd.get_num_views()), int(pd.get_num_tangential_poss())
    min_tof = int(pd.get_min_tof_pos_num())
    num_tof = int(pd.get_max_tof_pos_num()) - min_tof + 1
    sinograms_before = num_tof * sum(axial[s] for s in segments if s < segment) + (tof_bin - min_tof) * axial[segment]
    shape = (views, axial[segment], tangential)
    first = 1 + sinograms_before * views * tangential
    return np.arange(first, first + np.prod(shape)).reshape(shape).astype(np.float32)


def max_timing_poss(scanner: StirObject) -> int:
    """Number of unmashed TOF bins of a STIR scanner; 0 or 1 means not TOF."""
    getter = getattr(scanner, "get_max_num_timing_poss", None)
    if getter is None:
        return 0
    try:
        return int(getter())
    # guardlint: ignore[exceptions/no-silent-fallback] 0 means "not TOF", and find_tof_scanner raises if none is left
    except Exception:  # noqa: BLE001 - an unknown scanner may not answer at all
        return 0


def find_tof_scanner(stir: ModuleType, names: tuple[str, ...]) -> StirObject:
    """The first scanner of ``names`` that STIR knows and that has more than one TOF bin."""
    for name in names:
        scanner = stir.Scanner.get_scanner_from_name(name)
        if max_timing_poss(scanner) > 1:
            return scanner
    raise RuntimeError(f"none of these STIR scanners has TOF information: {', '.join(names)}")


def tof_mash_factors(max_bins: int, wanted_bins: int) -> list[int]:
    """The TOF mashing factors that leave at least 2 of ``max_bins`` bins, best first.

    Factors that divide ``max_bins`` come before the others, then the number of bins nearest to ``wanted_bins``,
    then the smaller number of bins.
    """
    return sorted(
        range(1, max_bins // 2 + 1),
        key=lambda mash: (max_bins % mash != 0, abs(max_bins // mash - wanted_bins), -mash),
    )


def _proj_data_info(
    stir: ModuleType, scanner: StirObject, max_ring_difference: int, num_views: int, num_tangential: int, tof_bins: int
) -> StirObject:
    """The ProjDataInfo with the best TOF mashing factor that this STIR accepts.

    STIR 6.5 only takes a factor that divides the scanner's TOF bins; 6.4 and older need an odd number of bins.
    """
    refused: RuntimeError | None = None
    for mash in tof_mash_factors(max_timing_poss(scanner), tof_bins):
        try:
            return stir.ProjDataInfo.construct_proj_data_info(
                scanner, 1, max_ring_difference, num_views, num_tangential, False, mash
            )
        except RuntimeError as error:  # try the next factor
            refused = error
    raise refused or RuntimeError("the scanner has no TOF bins")


def _empty_segment(stir: ModuleType, pd: StirObject, segment: int, tof_bin: int) -> StirObject:
    # same two overloads as SwigProjData._segment_by_view: (segment, make_odd, timing_pos), then SegmentIndices
    try:
        return pd.get_empty_segment_by_view(segment, False, tof_bin)
    # guardlint: ignore[exceptions/no-silent-fallback] the other overload; if that fails too, it raises
    except TypeError:
        return pd.get_empty_segment_by_view(stir.SegmentIndices(segment, tof_bin))


def _exam_info(stir: ModuleType) -> StirObject:
    try:
        return stir.ExamInfo(stir.ImagingModality(stir.ImagingModality.PT))
    # guardlint: ignore[exceptions/no-silent-fallback] a default ExamInfo is enough for generated data
    except Exception:  # noqa: BLE001 - older bindings: default ExamInfo
        return stir.ExamInfo()


def make_tof_projdata(
    stir: ModuleType,
    path: str,
    scanner_names: tuple[str, ...] = DEFAULT_SCANNERS,
    tof_bins: int = 5,
    view_mash: int = 8,
    num_tangential: int = 101,
    max_ring_difference: int = 1,
) -> StirObject:
    """Build the TOF ProjData in memory, fill it and write it to ``path`` (``.hs``). Returns the ProjData."""
    scanner = find_tof_scanner(stir, scanner_names)
    num_views = max(1, int(scanner.get_num_detectors_per_ring()) // 2 // view_mash)
    info = _proj_data_info(stir, scanner, max_ring_difference, num_views, num_tangential, tof_bins)
    pd = stir.ProjDataInMemory(_exam_info(stir), info)
    for segment in range(int(pd.get_min_segment_num()), int(pd.get_max_segment_num()) + 1):
        for tof_bin in range(int(pd.get_min_tof_pos_num()), int(pd.get_max_tof_pos_num()) + 1):
            seg = _empty_segment(stir, pd, segment, tof_bin)
            seg.fill(fill_values(pd, segment, tof_bin).flat)
            pd.set_segment(seg)
    pd.write_to_file(path)
    return pd


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Write a small TOF projection data file with the STIR Python bindings.")
    p.add_argument("path", help="output Interfile header, e.g. tof_small.hs")
    p.add_argument("--scanner", action="append", help="STIR scanner name (may be repeated; default: a TOF list)")
    p.add_argument(
        "--tof-bins",
        type=int,
        default=5,
        help="about this many TOF bins after mashing, preferably a number that divides the scanner's (default 5)",
    )
    args = p.parse_args(argv)
    if not args.path.endswith(".hs"):
        p.error("the output path must end in .hs")
    if args.tof_bins < 2:
        p.error("--tof-bins must be at least 2")
    Path(args.path).parent.mkdir(parents=True, exist_ok=True)

    stir = importlib.import_module("stir")  # only needed here, so --help works without STIR

    names = tuple(args.scanner) if args.scanner else DEFAULT_SCANNERS
    pd = make_tof_projdata(stir, args.path, names, args.tof_bins)
    print(
        f"wrote {args.path}: segments {pd.get_min_segment_num()}..{pd.get_max_segment_num()}, "
        f"TOF bins {pd.get_min_tof_pos_num()}..{pd.get_max_tof_pos_num()}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
