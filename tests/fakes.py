# SPDX-License-Identifier: Apache-2.0
"""Shared test doubles. None of these need Qt or STIR."""

from __future__ import annotations

import dataclasses
import types

import numpy as np

from pet_projection_data_visualization.model import ProjDataInfo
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
    src.info = dataclasses.replace(src.info, min_tof=min_tof, max_tof=min_tof + n - 1, name=f"tof from {min_tof}")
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
    """Also offers ``get_sinogram`` (like the STIR adapter) and counts those reads separately."""

    def __init__(self, inner):
        super().__init__(inner)
        self.sinogram_reads = 0

    def get_sinogram(self, segment, axial, tof_bin):
        self.sinogram_reads += 1
        if self.fail:
            raise OSError("disk went away")
        return self.inner.get_sinogram(segment, axial, tof_bin)


class LazyTofSource:
    """Large-shaped TOF data made on demand, one (segment, TOF bin) at a time, and never kept (like a file).

    Values depend on segment, bin and position, so reductions can be checked. Counts ``get_segment`` and
    ``get_sinogram`` calls."""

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
        self.sinogram_reads = 0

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


class FakeGateway:
    def __init__(self, source: ArraySource | None = None, stir_version: tuple[int, int] | None = (6, 5)):
        self.source = source or small_demo()
        self.stir_version = stir_version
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
class FakeArray:
    def __init__(self, a):
        self._a = a

    def as_array(self):
        return self._a


class FakeSegment(FakeArray):
    """``as_array`` returns ``a``; ``get_sinogram`` is served from ``truth`` (view, axial, tang)."""

    def __init__(self, a, truth=None):
        super().__init__(a)
        self._truth = a if truth is None else truth

    def get_sinogram(self, axial):
        return FakeArray(self._truth[:, axial, :])


class FakeProjData:
    """Segments -1..1, 4 views, 5 tangential (-2..2), TOF bins -1..1; axial 3 + (1 - |s|)."""

    def __init__(self, transpose: bool = False):
        rng = np.random.default_rng(0)
        self.data = {
            (s, t): rng.random((4, 3 + (1 - abs(s)), 5)).astype(np.float32) for s in (-1, 0, 1) for t in (-1, 0, 1)
        }
        self.transpose = transpose

    get_min_segment_num = lambda self: -1  # noqa: E731
    get_max_segment_num = lambda self: 1  # noqa: E731
    get_min_view_num = lambda self: 0  # noqa: E731
    get_max_view_num = lambda self: 3  # noqa: E731
    get_min_tangential_pos_num = lambda self: -2  # noqa: E731
    get_max_tangential_pos_num = lambda self: 2  # noqa: E731
    get_min_tof_pos_num = lambda self: -1  # noqa: E731
    get_max_tof_pos_num = lambda self: 1  # noqa: E731

    def get_min_axial_pos_num(self, segment):
        return 0

    def get_max_axial_pos_num(self, segment):
        return 3 + (1 - abs(segment)) - 1

    def get_segment_by_view(self, seg_or_idx, tof=0):
        """Both SWIG overloads: (segment, timing_pos) and (SegmentIndices)."""
        seg, tof = (seg_or_idx, tof) if isinstance(seg_or_idx, int) else (seg_or_idx.seg, seg_or_idx.tof)
        a = self.data[(seg, tof)]
        return FakeSegment(a.transpose(1, 0, 2).copy() if self.transpose else a, truth=a)

    def get_sinogram(self, axial, segment, make_num_tangential_poss_odd=False, timing_pos=0):
        return FakeArray(self.data[(segment, timing_pos)][:, axial - self.get_min_axial_pos_num(segment), :])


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

    class ProjData:
        @staticmethod
        def read_from_file(name):
            if name == "missing.hs":
                raise RuntimeError("no such file")
            return pd

    return types.SimpleNamespace(SegmentIndices=SegmentIndices, ProjData=ProjData)
