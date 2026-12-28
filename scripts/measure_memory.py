# SPDX-License-Identifier: Apache-2.0
"""Measure the memory the viewer's data model uses (no Qt), on a file or on large, synthetic TOF data.

    python scripts/measure_memory.py scan.hs [--stir-path DIR] [--cache-size 1024]
    python scripts/measure_memory.py [--tof-bins 33] [--views 272] [--tangential 415] [--rings 71]
                                     [--max-segment 4] [--cache-size 1024]

Give a file to learn what the data model needs for it; the window comes on top. A numpy file that is
compressed or in Fortran order is read before the start, so its values are in the numbers from the start on. The synthetic data are for comparing versions of the data
model without STIR: they are generated on demand, one (segment, TOF bin) at a time, as a single array. STIR
makes copies of its own while it reads a segment, so a STIR file needs more than synthetic data of its size.

The script walks through what a user does (open, play the TOF bins, step through segments, switch to
Sum/Mean/Max, lock to the global range, go back to a slice seen before) and prints, for each step:

* ``peak RSS``: the peak resident set size, that is all memory of the process, STIR's included. On Linux it is the
  peak during that step. Where it cannot be reset (macOS) it is the peak so far, and the heading says so.
  Windows has none,
* ``traced``: the peak of Python and numpy allocations during that step (``tracemalloc``). STIR's are not in it,
* ``cached``: the bytes held by the dataset's caches afterwards,
* the time the step took.

Run it once per setting in a fresh process: memory that was freed may stay with the process.
"""

from __future__ import annotations

import argparse
import sys
import time
import tracemalloc
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import numpy.typing as npt

from pet_projection_data_visualization.model import ProjDataInfo, ProjDataset, ProjDataSource, Selection, TofMode
from pet_projection_data_visualization.sources.loader import make_source

MIB = 1 << 20


class SyntheticTofSource:
    """A ``ProjDataSource`` that makes each (segment, TOF bin) when asked and keeps nothing.

    Segment ``s`` covers ``rings - |s|`` axial positions (span 1, like STIR's segments); every value of
    a (segment, bin) is ``1 + bin_index + |s|``, so results are easy to check."""

    def __init__(self, tof_bins: int, views: int, tangential: int, rings: int, max_segment: int) -> None:
        if not 0 <= max_segment < rings:
            raise ValueError("need 0 <= max_segment < rings")
        half = tangential // 2
        self.info = ProjDataInfo(
            name="synthetic TOF",
            min_segment=-max_segment,
            max_segment=max_segment,
            min_view=0,
            max_view=views - 1,
            min_tangential=-half,
            max_tangential=tangential - 1 - half,
            axial_ranges={s: (0, rings - abs(s) - 1) for s in range(-max_segment, max_segment + 1)},
            min_tof=-(tof_bins // 2),
            max_tof=tof_bins - 1 - tof_bins // 2,
        )

    def value(self, segment: int, tof_bin: int) -> float:
        return float(1 + tof_bin - self.info.min_tof + abs(segment))

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return np.full(self.info.expected_shape(segment), self.value(segment, tof_bin), dtype=np.float32)

    def get_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return np.full((self.info.num_views, self.info.num_tangential), self.value(segment, tof_bin), dtype=np.float32)


def reset_peak_rss() -> bool:
    """Start a new peak resident set size at the present size. False where that is not possible: it is Linux only,
    and some containers do not allow it."""
    try:
        Path("/proc/self/clear_refs").write_text("5", encoding="ascii")
    # guardlint: ignore[exceptions/no-silent-fallback] False is documented, and the report says "so far"
    except OSError:
        return False
    return True


def peak_rss_mib() -> float | None:
    """Peak resident set size of this process in MiB, since ``reset_peak_rss`` if that worked, else since the
    process started (None where there is no such number, on Windows)."""
    if sys.platform == "linux":  # getrusage does not notice a reset
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) / 1024
    try:
        import resource
    # guardlint: ignore[exceptions/no-silent-fallback] None is documented, and the report shows no number
    except ImportError:  # Windows
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / MIB if sys.platform == "darwin" else peak / 1024  # bytes on macOS, KiB on Linux


def cached_mib(ds: ProjDataset) -> float:
    return ds.cached_bytes / MIB


class CountedSource:
    """The segments of ``source``, and how many were read."""

    def __init__(self, source: ProjDataSource) -> None:
        self.info, self.reads, self._source = source.info, 0, source

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        self.reads += 1
        return self._source.get_segment(segment, tof_bin)


@contextmanager
def step(name: str, ds: ProjDataset, rows: list[dict[str, object]]) -> Generator[None, None, None]:
    reset_peak_rss()
    tracemalloc.reset_peak()
    base = tracemalloc.get_traced_memory()[0]
    t0 = time.perf_counter()
    yield
    seconds = time.perf_counter() - t0
    rows.append(
        {
            "step": name,
            "peak_rss_mib": peak_rss_mib(),
            "peak_traced_mib": (tracemalloc.get_traced_memory()[1] - base) / MIB,
            "cached_mib": cached_mib(ds),
            "seconds": seconds,
        }
    )


def run(src: ProjDataSource, cache_bytes: int | None, report: Callable[[str], None] = print) -> list[dict[str, object]]:
    """Walk through a typical session; returns one row per step (also printed through ``report``)."""
    info = src.info
    sel = Selection.initial(info)
    segment = sel.segment  # 0, or the first one of data without it
    seg_mib = info.num_views * info.num_axial(segment) * info.num_tangential * 4 / MIB
    report(
        f"data: {info.num_tof_bins} TOF bins, {info.num_views} views, {info.num_tangential} tangential, "
        f"segments {info.min_segment}..{info.max_segment}; segment {segment} is {seg_mib:.1f} MiB per TOF bin, "
        f"{seg_mib * info.num_tof_bins:.0f} MiB for all bins; total {info.total_bins * 4 / MIB:.0f} MiB"
    )
    report(f"cache budget: {'unlimited' if cache_bytes is None else f'{cache_bytes / MIB:.0f} MiB'}")
    per_step = reset_peak_rss()
    start = peak_rss_mib()
    report(f"start: {'RSS' if per_step else 'peak RSS so far'} {'n/a' if start is None else f'{start:.0f} MiB'}")
    tracemalloc.start()
    rows: list[dict[str, object]] = []
    ds = ProjDataset(src, cache_bytes=cache_bytes)
    with step("open (first slice)", ds, rows):
        ds.slice(sel)
    with step("play all TOF bins of one segment", ds, rows):
        for k in info.tof_bins:
            ds.segment_array(segment, TofMode.BIN, k)
    with step("step through all segments (one bin)", ds, rows):
        for s in info.segments:
            ds.segment_array(s, TofMode.BIN, info.min_tof)
    with step("switch to Sum, Mean, Max (same segment)", ds, rows):
        for mode in (TofMode.SUM, TofMode.MEAN, TofMode.MAX):
            ds.segment_array(segment, mode)
    with step("step through all segments in Sum", ds, rows):
        for s in info.segments:
            ds.segment_array(s, TofMode.SUM)
    with step("global range, single bins", ds, rows):
        ds.global_range(sel)
    with step("global range, Sum", ds, rows):
        ds.global_range(Selection.initial(info).with_tof_mode(TofMode.SUM))
    counted = CountedSource(src)
    ds.source = counted
    with step("back to a cached slice (Sum, last segment)", ds, rows):
        ds.segment_array(info.max_segment, TofMode.SUM)
    rows[-1]["rereads"] = counted.reads
    tracemalloc.stop()
    peak_heading = "peak RSS" if per_step else "peak RSS so far"
    report(f"{'step':45} {peak_heading:>15} {'traced':>9} {'cached':>9} {'time':>8}")
    for r in rows:
        rss = r["peak_rss_mib"]
        report(
            f"{r['step']!s:45} {'n/a' if rss is None else f'{rss:.0f} MiB':>15} "
            f"{r['peak_traced_mib']:6.0f} MiB {r['cached_mib']:6.0f} MiB {r['seconds']:7.3f}s"
        )
    if per_step and start is not None:  # a peak from before the start could hide the largest one here
        working = max(float(str(r["peak_rss_mib"])) - float(str(r["cached_mib"])) for r in rows) - start
        report(
            f"most above the start and what is cached afterwards: {working:.0f} MiB, "
            f"{working / seg_mib:.1f} times segment {segment}"
        )
    report(f"re-reads when going back to the cached slice: {rows[-1]['rereads']}")
    return rows


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("file", nargs="?", help="a file the viewer opens (.hs, .npy, .npz); without it, synthetic data")
    p.add_argument("--stir-path", metavar="DIR", help="folder with STIR's Python module, as for the viewer")
    p.add_argument("--tof-bins", type=int, default=33, help="this and the next four: size of the synthetic data")
    p.add_argument("--views", type=int, default=272)
    p.add_argument("--tangential", type=int, default=415)
    p.add_argument("--rings", type=int, default=71, help="axial positions of segment 0")
    p.add_argument("--max-segment", type=int, default=4, help="segments -N..N")
    p.add_argument(
        "--cache-size",
        type=int,
        default=1024,
        metavar="MIB",
        help="cache budget in MiB (default 1024, the viewer's default); -1 for unlimited",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    a = p.parse_args(argv)
    if a.file and not Path(a.file).exists():
        p.error(f"no such file: {a.file}")
    src = (
        make_source(a.file, a.stir_path)
        if a.file
        else SyntheticTofSource(a.tof_bins, a.views, a.tangential, a.rings, a.max_segment)
    )
    run(src, None if a.cache_size < 0 else a.cache_size * MIB)
    return 0


if __name__ == "__main__":
    sys.exit(main())
