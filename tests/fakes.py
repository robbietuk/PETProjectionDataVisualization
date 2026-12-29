# SPDX-License-Identifier: Apache-2.0
"""Shared test doubles. None of these need Qt or STIR."""

from __future__ import annotations

import ctypes
import dataclasses
import math
import sys
import types
from collections.abc import Callable

import numpy as np
import pytest

from helpers import need
from pet_projection_data_visualization.model import ProjDataInfo, StirInUse
from pet_projection_data_visualization.sources import ArraySource, make_demo_source
from pet_projection_data_visualization.stir_interface import ProjDataLayout


def small_demo(**kw) -> ArraySource:
    args = {"num_segments": 3, "num_views": 12, "num_tangential": 15, "axial_base": 8, "tof_bins": 5}
    args.update(kw)
    return make_demo_source(**args)


def non_tof_source(seed: int = 1) -> ArraySource:
    rng = np.random.default_rng(seed)
    return ArraySource({-1: rng.random((6, 3, 7)), 0: rng.random((6, 4, 7)), 1: rng.random((6, 3, 7))}, name="non-tof")


def shifted_tof_source(min_tof: int, **kw) -> ArraySource:
    """A small TOF demo whose TOF bins start at ``min_tof`` (STIR numbers them around zero)."""
    src = small_demo(**kw)
    n = src.info.num_tof_bins
    src.info = dataclasses.replace(
        src.info,
        min_tof=min_tof,
        max_tof=min_tof + n - 1,
        name=f"tof from {min_tof}",
        geometry=dataclasses.replace(need(src.info.geometry), min_tof=min_tof),
    )
    return src


# No axis starts at 0, and each segment has its own axial numbers. STIR's data in memory can have such axial and
# tangential numbers; the views and TOF bins are shifted too, so that a wrong offset shows on every axis.
SHIFTED = ProjDataInfo(
    name="numbered from elsewhere",
    min_segment=-1,
    max_segment=1,
    min_view=3,
    max_view=6,
    min_tangential=-1,
    max_tangential=3,
    axial_ranges={-1: (2, 4), 0: (5, 8), 1: (-4, -2)},
    min_tof=-4,
    max_tof=-2,
)


def shifted_value(segment: int, view: int, axial: int, tangential: int, tof: int) -> float:
    """What the bin with these numbers holds in the data of ``SHIFTED``: no other bin holds the same."""
    return float(100_000 * (segment + 2) + 10_000 * (tof + 5) + 1000 * view + 10 * (axial + 5) + tangential + 1)


def shifted_segment(segment: int, tof: int) -> np.ndarray:
    i = SHIFTED
    first, last = i.axial_range(segment)
    tangentials = range(i.min_tangential, i.max_tangential + 1)
    return np.array(
        [
            [[shifted_value(segment, view, axial, t, tof) for t in tangentials] for axial in range(first, last + 1)]
            for view in range(i.min_view, i.max_view + 1)
        ],
        dtype=np.float32,
    )


def shifted_source() -> ArraySource:
    """The data of ``SHIFTED``, without STIR."""
    src = ArraySource({s: np.stack([shifted_segment(s, k) for k in SHIFTED.tof_bins]) for s in SHIFTED.segments})
    src.info = SHIFTED
    return src


class CountingSource:
    """Wraps a source and counts ``get_segment`` calls; can be told to fail."""

    def __init__(self, inner):
        self.inner, self.info, self.reads, self.fail = inner, inner.info, 0, False

    def get_segment(self, segment, tof_bin):
        self.reads += 1
        if self.fail:
            raise OSError("disk went away")
        return self.inner.get_segment(segment, tof_bin)


class SinogramCountingSource(CountingSource):
    """Also offers ``get_sinogram`` and ``get_viewgram`` (like the STIR adapter) and counts those reads separately."""

    def __init__(self, inner):
        super().__init__(inner)
        self.sinogram_reads = self.viewgram_reads = 0

    def get_sinogram(self, segment, axial, tof_bin):
        self.sinogram_reads += 1
        if self.fail:
            raise OSError("disk went away")
        return self.inner.get_sinogram(segment, axial, tof_bin)

    def get_viewgram(self, segment, view, tof_bin):
        self.viewgram_reads += 1
        if self.fail:
            raise OSError("disk went away")
        return self.inner.get_viewgram(segment, view, tof_bin)


class LazyTofSource:
    """Large-shaped TOF data made on demand, one (segment, TOF bin) at a time, and never kept (like a file).

    Values depend on segment, bin and position, so reductions can be checked. Counts ``get_segment``,
    ``get_sinogram`` and ``get_viewgram`` calls."""

    def __init__(
        self, tof_bins: int = 31, views: int = 48, tangential: int = 65, rings: int = 24, max_segment: int = 3
    ):
        self.info = ProjDataInfo(
            name="lazy TOF",
            min_segment=-max_segment,
            max_segment=max_segment,
            min_view=0,
            max_view=views - 1,
            min_tangential=-(tangential // 2),
            max_tangential=tangential - 1 - tangential // 2,
            axial_ranges={s: (0, rings - abs(s) - 1) for s in range(-max_segment, max_segment + 1)},
            min_tof=-(tof_bins // 2),
            max_tof=tof_bins - 1 - tof_bins // 2,
        )
        self.reads = 0
        self.sinogram_reads = self.viewgram_reads = 0

    def get_segment(self, segment, tof_bin):
        self.reads += 1
        v, a, t = self.info.expected_shape(segment)
        f = np.float32
        out = np.add.outer(
            np.add.outer(np.arange(v, dtype=f), np.arange(a, dtype=f) * f(0.5)), np.arange(t, dtype=f) * f(0.25)
        )
        out *= f(1 + 0.1 * (tof_bin - self.info.min_tof))
        out += f(abs(segment))
        return out

    def get_sinogram(self, segment, axial, tof_bin):
        self.sinogram_reads += 1
        self.reads -= 1  # counted as a sinogram read only
        # a copy: a view would keep the whole segment alive behind a sinogram-sized ``nbytes``
        return self.get_segment(segment, tof_bin)[:, axial - self.info.axial_range(segment)[0], :].copy()

    def get_viewgram(self, segment, view, tof_bin):
        self.viewgram_reads += 1
        self.reads -= 1  # counted as a viewgram read only
        return self.get_segment(segment, tof_bin)[view - self.info.min_view].copy()


def huge_source(bins_per_tof_bin: int, tof_bins: int = 3) -> ArraySource:
    """The layout of a file with that many values in each TOF bin, all in one row, without the values."""
    src = small_demo()
    src.info = ProjDataInfo(
        name="huge",
        min_segment=0,
        max_segment=0,
        min_view=0,
        max_view=0,
        min_tangential=0,
        max_tangential=bins_per_tof_bin - 1,
        axial_ranges={0: (0, 0)},
        min_tof=0,
        max_tof=tof_bins - 1,
    )
    return src


# ---- gateway-level fakes ---------------------------------------------------------------
def layout_of(info: ProjDataInfo) -> ProjDataLayout:
    return ProjDataLayout(
        info.min_segment,
        info.max_segment,
        info.min_view,
        info.max_view,
        info.min_tangential,
        info.max_tangential,
        info.min_tof,
        info.max_tof,
        dict(info.axial_ranges),
    )


class FakeHandle:
    """A ``StirProjDataHandle`` backed by an ArraySource."""

    def __init__(self, source: ArraySource, name: str = "fake.hs", meta: dict | None = None):
        self._src, self.name, self._meta, self.reads = source, name, meta or {}, 0
        self.warnings: tuple[str, ...] = ()

    def layout(self) -> ProjDataLayout:
        return layout_of(self._src.info)

    def metadata(self) -> dict[str, str]:
        return dict(self._meta)

    def read_segment(self, segment, tof_bin):
        self.reads += 1
        return self._src.get_segment(segment, tof_bin)

    def read_sinogram(self, segment, axial, tof_bin):
        self.sinogram_reads = getattr(self, "sinogram_reads", 0) + 1
        return self._src.get_sinogram(segment, axial, tof_bin)

    def read_viewgram(self, segment, view, tof_bin):
        return self._src.get_viewgram(segment, view, tof_bin)

    def geometry(self):
        return self._src.info.geometry or self._src.info.geometry_note


class FakeGateway:
    def __init__(self, source: ArraySource | None = None, stir_version: tuple[int, int] | None = (6, 5)):
        self.source = source or small_demo()
        self.stir_version = stir_version
        self.stir_in_use = StirInUse("/opt/stir/python", stir_version)
        self.opened: list[str] = []
        self.wrapped: list[object] = []

    def open(self, filename):
        if "missing" in filename:
            raise OSError(f"cannot read {filename}")
        self.opened.append(filename)
        return FakeHandle(self.source, name=filename)

    def wrap(self, projdata):
        self.wrapped.append(projdata)
        return FakeHandle(self.source, name="wrapped")


# ---- a fake `stir` module, mimicking the SWIG API surface the real gateway calls ----------
# test_fake_is_like_stir.py checks that reading is as strict as in STIR 6.5
class FakeArray:
    def __init__(self, a):
        self._a = a

    def as_array(self):
        """A new array with one reference too many, as in STIR, which never frees it."""
        out = self._a.copy()
        if sys.implementation.name == "cpython":
            ctypes.pythonapi.Py_IncRef(ctypes.py_object(out))
        return out

    as_array.__module__ = "stir"  # the viewer gives that reference back only for STIR's own methods


def _with_odd_columns(a: np.ndarray, make_odd: bool) -> np.ndarray:
    """STIR's ``make_num_tangential_poss_odd``: an even number of tangential positions gets one more, of zeros."""
    return np.pad(a, ((0, 0), (0, 1))) if make_odd and a.shape[1] % 2 == 0 else a


class FakeSegment(FakeArray):
    """``as_array`` returns ``a``; ``get_sinogram`` is served from ``truth`` (view, axial, tang),
    whose axial positions are numbered from ``first_axial``."""

    def __init__(self, a, truth=None, first_axial=0):
        super().__init__(a)
        self._truth = a if truth is None else truth
        self._first_axial = first_axial

    def get_sinogram(self, axial):
        index = axial - self._first_axial
        if not 0 <= index < self._truth.shape[1]:  # not an exception, which the viewer could catch
            pytest.fail(f"can end the whole process: the segment has no axial position {axial}")
        return FakeArray(self._truth[:, index, :])


class FakeScanner:
    """What the gateway asks a ``stir.Scanner``. ``kind=None``: a STIR without ``get_scanner_geometry``."""

    def __init__(self, radius=100.0, rings=4, detectors=32, spacing=5.0, kind="Cylindrical", crystals=(4, 2)):
        self._radius, self._rings, self._detectors, self._spacing = radius, rings, detectors, spacing
        self._kind, self._crystals = kind, crystals

    def get_name(self):
        return "Fake"

    def get_effective_ring_radius(self):
        return self._radius

    def get_num_rings(self):
        return self._rings

    def get_ring_spacing(self):
        return self._spacing

    def get_num_detectors_per_ring(self):
        return self._detectors

    def get_intrinsic_azimuthal_tilt(self):
        return 0.1

    def get_scanner_geometry(self):
        if self._kind is None:
            raise AttributeError("get_scanner_geometry")
        return self._kind

    def _crystals_per_block(self):
        if self._crystals is None:
            raise AttributeError("get_num_..._crystals_per_block")
        return self._crystals

    def get_num_transaxial_crystals_per_block(self):
        return self._crystals_per_block()[0]

    def get_num_axial_crystals_per_block(self):
        return self._crystals_per_block()[1]

    def get_num_transaxial_blocks(self):
        raise AssertionError("crashes the whole process on an unknown scanner: must not be called")


class FakeProjDataInfo:
    """Where the bins of ``FakeProjData`` lie. s0 is not 0, as with an even number of tangential positions."""

    PHI0, S0, HALF_DISTANCE, SAMPLING = 0.1, 3.0, 10.0, 5.0

    def __init__(self, scanner: FakeScanner):
        self.scanner = scanner

    def get_scanner(self):
        return self.scanner

    def get_phi(self, b):
        return self.PHI0 + b.view * math.pi / 4

    def get_s(self, b):
        return self.S0 + 20.0 * b.tangential

    def get_sampling_in_m(self, b):
        return self.SAMPLING

    def get_m(self, b):
        raise AssertionError("ends the whole process for some trimmed data: must not be called")

    def get_tantheta(self, b):
        return self.HALF_DISTANCE * b.segment / math.sqrt(100.0**2 - self.get_s(b) ** 2)

    def get_k(self, b):
        return 40.0 * b.tof

    def get_min_ring_difference(self, segment):
        return 2 * segment

    get_max_ring_difference = get_min_ring_difference


class FakeProjData:
    """Segments -1..1, 4 views, 6 tangential (-3..2), TOF bins -1..1; axial 3 + (1 - |s|).
    The first bin of every segment and TOF bin is NaN.
    With a ``scanner`` it also knows where its bins lie."""

    def __init__(self, transpose: bool = False, scanner: FakeScanner | None = None):
        if scanner is not None:
            self.get_proj_data_info = lambda: FakeProjDataInfo(scanner)
        rng = np.random.default_rng(0)
        self.data = {
            (s, t): rng.random((4, 3 + (1 - abs(s)), 6)).astype(np.float32) for s in (-1, 0, 1) for t in (-1, 0, 1)
        }
        for a in self.data.values():
            a[0, 0, 0] = np.nan
        self.transpose = transpose

    def get_min_segment_num(self) -> int:
        return -1

    def get_max_segment_num(self) -> int:
        return 1

    def get_min_view_num(self) -> int:
        return 0

    def get_max_view_num(self) -> int:
        return 3

    def get_min_tangential_pos_num(self) -> int:
        return -3

    def get_max_tangential_pos_num(self) -> int:
        return 2

    def get_min_tof_pos_num(self) -> int:
        return -1

    def get_max_tof_pos_num(self) -> int:
        return 1

    def get_min_axial_pos_num(self, segment) -> int:
        return 0

    def get_max_axial_pos_num(self, segment) -> int:
        return 3 + (1 - abs(segment)) - 1

    def _part(self, error: str, segment: int, tof: int, axial: int | None = None, view: int | None = None):
        """All of one segment and TOF bin. ``RuntimeError``, as in STIR, if it, or this part of it, does not exist."""
        exists = (
            self.get_min_segment_num() <= segment <= self.get_max_segment_num()
            and self.get_min_tof_pos_num() <= tof <= self.get_max_tof_pos_num()
            and (axial is None or self.get_min_axial_pos_num(segment) <= axial <= self.get_max_axial_pos_num(segment))
            and (view is None or self.get_min_view_num() <= view <= self.get_max_view_num())
        )
        if not exists:
            raise RuntimeError(error)
        return self.data[(segment, tof)]

    def get_segment_by_view(self, seg_or_idx, tof=0):
        """Both SWIG overloads: (segment, timing_pos) and (SegmentIndices)."""
        seg, tof = (seg_or_idx, tof) if isinstance(seg_or_idx, int) else (seg_or_idx.seg, seg_or_idx.tof)
        a = self._part("ProjDataFromStream: error reading data", seg, tof)
        shown = a.transpose(1, 0, 2).copy() if self.transpose else a
        return FakeSegment(shown, truth=a, first_axial=self.get_min_axial_pos_num(seg))

    def get_sinogram(self, axial, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        a = self._part("Sinogram constructed with out-of-range indices", segment, timing_pos, axial=axial)
        a = a[:, axial - self.get_min_axial_pos_num(segment)]
        return FakeArray(_with_odd_columns(a, make_num_tangential_poss_odd))

    def get_viewgram(self, view, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        a = self._part("Viewgram constructed with out-of-range indices", segment, timing_pos, view=view)
        a = a[view - self.get_min_view_num()]
        return FakeArray(_with_odd_columns(a, make_num_tangential_poss_odd))


class ShiftedProjData(FakeProjData):
    """The data of ``SHIFTED``, as STIR gives it."""

    def __init__(self, scanner: FakeScanner | None = None):
        super().__init__(scanner=scanner)
        self.data = {(s, k): shifted_segment(s, k) for s in SHIFTED.segments for k in SHIFTED.tof_bins}

    def get_min_view_num(self) -> int:
        return SHIFTED.min_view

    def get_max_view_num(self) -> int:
        return SHIFTED.max_view

    def get_min_tangential_pos_num(self) -> int:
        return SHIFTED.min_tangential

    def get_max_tangential_pos_num(self) -> int:
        return SHIFTED.max_tangential

    def get_min_tof_pos_num(self) -> int:
        return SHIFTED.min_tof

    def get_max_tof_pos_num(self) -> int:
        return SHIFTED.max_tof

    def get_min_axial_pos_num(self, segment) -> int:
        return SHIFTED.axial_range(segment)[0]

    def get_max_axial_pos_num(self, segment) -> int:
        return SHIFTED.axial_range(segment)[1]


class FakeProjDataIndicesOnly(FakeProjData):
    """Only the SegmentIndices overload (exercises the gateway's fallback)."""

    def get_segment_by_view(self, idx):  # pyrefly: ignore[bad-override]  # this STIR lacks the other overload
        if isinstance(idx, int):
            raise TypeError("in method 'get_segment_by_view', argument 2 of type 'stir::SegmentIndices const &'")
        return super().get_segment_by_view(idx)


def make_fake_stir(pd: FakeProjData):
    class SegmentIndices:
        def __init__(self, seg, tof):
            self.seg, self.tof = seg, tof

    class Bin:
        def __init__(self, segment, view, axial, tangential, tof=0):
            self.segment, self.view, self.axial, self.tangential, self.tof = segment, view, axial, tangential, tof

    class ProjData:
        @staticmethod
        def read_from_file(name):
            if name == "missing.hs":
                raise RuntimeError("no such file")
            return pd

    return types.SimpleNamespace(SegmentIndices=SegmentIndices, ProjData=ProjData, Bin=Bin)


def one_value_at_axial_0(value: float, others: float = 200.0) -> ArraySource:
    """Counts up to ``others``, except at axial position 0, where every bin holds ``value``."""
    data = np.random.default_rng(0).random((8, 4, 10), np.float32) * others
    data[:, 0] = value
    return ArraySource({0: data})


class FakeStreamProjData(FakeProjData):
    """Fails like STIR on a file: once a read of one of ``missing`` (segment, TOF bin) has failed, every later
    read of this object does. ``missing`` is shared, so a test can change what the file holds."""

    def __init__(self, missing: set[tuple[int, int]]):
        super().__init__()
        self.missing, self.broken = missing, False

    def _seek(self, segment: int, tof: int) -> None:
        if self.broken:
            raise RuntimeError("error in stream state before reading\n")
        if (segment, tof) in self.missing:
            self.broken = True
            raise RuntimeError("error reading data")

    def get_segment_by_view(self, seg_or_idx, tof=0):
        self._seek(seg_or_idx, tof)
        return super().get_segment_by_view(seg_or_idx, tof)

    def get_sinogram(self, axial, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        self._seek(segment, timing_pos)
        return super().get_sinogram(axial, segment, make_num_tangential_poss_odd, timing_pos)

    def get_viewgram(self, view, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        self._seek(segment, timing_pos)
        return super().get_viewgram(view, segment, make_num_tangential_poss_odd, timing_pos)


class FakeGeProjData(FakeProjData):
    """Like STIR's class for GE raw data (RDF9), which has viewgrams and segments but no single sinograms.
    Without TOF, unless asked for. The first axial position is 1."""

    def __init__(self, tof: bool = False) -> None:
        super().__init__()
        self.sinograms_asked = self.segments_read = 0
        if not tof:
            self.get_min_tof_pos_num = self.get_max_tof_pos_num = lambda: 0
            self.data = {(segment, k): a for (segment, k), a in self.data.items() if k == 0}

    def get_min_axial_pos_num(self, segment):
        return 1

    def get_max_axial_pos_num(self, segment):
        return super().get_max_axial_pos_num(segment) + 1

    def get_segment_by_view(self, seg_or_idx, tof=0):
        self.segments_read += 1
        return super().get_segment_by_view(seg_or_idx, tof)

    def get_sinogram(self, axial, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        self.sinograms_asked += 1
        raise RuntimeError("ProjDataGEHDF5::get_sinogram not implemented yet")


class FakeUpdateService:
    """An ``UpdateService`` without network: ``progress`` and ``done`` are the callbacks of the download."""

    def __init__(self, tag: str | None = "v2027.1.0", can_install: bool = True) -> None:
        self.tag, self.can_install = tag, can_install
        self.asked = self.cancelled = self.started = 0
        self.problem: OSError | None = None
        self.found: tuple[int, int, bool] | None = None  # what ``look_at`` answers
        self.whole = False
        self.progress: Callable[[int, int], None] = lambda *_: None
        self.done: Callable[[str | None], None] = lambda *_: None

    def ask_latest(self, answer: Callable[[str | None], None]) -> None:
        self.asked += 1
        answer(self.tag)

    def look_at(self, version: str, answer: Callable[[int, int, bool], None]) -> None:
        if self.found is not None:
            answer(*self.found)

    def download(
        self,
        version: str,
        progress: Callable[[int, int], None],
        done: Callable[[str | None], None],
        whole: bool = False,
    ) -> None:
        self.version, self.progress, self.done, self.whole = version, progress, done, whole

    def cancel_download(self) -> None:
        self.cancelled += 1

    def start_installer(self) -> None:
        if self.problem is not None:
            raise self.problem
        self.started += 1
