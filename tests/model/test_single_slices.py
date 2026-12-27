# SPDX-License-Identifier: Apache-2.0
"""Sinograms and viewgrams that ``ProjDataset.slice`` reads on their own, without the whole segment (issue #108)."""

from dataclasses import replace

import numpy as np
import pytest

from fakes import CountingSource, LazyTofSource, SinogramCountingSource, small_demo
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode, TofMode
from pet_projection_data_visualization.model.header import HeaderReport
from pet_projection_data_visualization.sources import ArraySource

SINGLE = [SliceMode.SINOGRAM, SliceMode.VIEWGRAM]


def initial(src, slice_mode: SliceMode, tof_mode: TofMode = TofMode.BIN) -> Selection:
    return Selection.initial(src.info).with_slice_mode(slice_mode).with_tof_mode(tof_mode)


def moved(src, sel: Selection, delta: int) -> Selection:
    dim = sel.active_dimension
    return sel.with_value(src.info, dim, sel.get(dim) + delta)


def plane_reads(src: SinogramCountingSource) -> int:
    return src.sinogram_reads + src.viewgram_reads


@pytest.mark.parametrize("cache_bytes", [0, None])
@pytest.mark.parametrize("tof_mode", list(TofMode))
@pytest.mark.parametrize("slice_mode", SINGLE)
def test_the_first_slice_of_a_segment_reads_only_that_slice(slice_mode, tof_mode, cache_bytes):
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes)
    per_slice = 1 if tof_mode is TofMode.BIN else src.info.num_tof_bins
    for n, segment in enumerate((0, 1, -2), start=1):
        sel = initial(src, slice_mode, tof_mode).with_value(src.info, "segment", segment)
        # without plane reads the same slice comes out of the whole segment
        expected = ProjDataset(CountingSource(src.inner)).slice(sel)
        for _ in range(2):  # the second time from the cache, whatever its size
            image = ds.slice(sel)
            np.testing.assert_array_equal(image.data, expected.data)
            assert image.data.dtype == np.float32
            assert (image.row_axis, image.row_origin) == (expected.row_axis, expected.row_origin)
            assert (image.col_axis, image.col_origin) == (expected.col_axis, expected.col_origin)
        assert (src.reads, plane_reads(src)) == (0, n * per_slice)


@pytest.mark.parametrize("tof_mode", list(TofMode))
@pytest.mark.parametrize("slice_mode", SINGLE)
def test_stepping_reads_the_whole_segment_once(slice_mode, tof_mode):
    src = SinogramCountingSource(LazyTofSource())
    ds, whole = ProjDataset(src, cache_bytes=0), ProjDataset(CountingSource(src.inner))
    sel = initial(src, slice_mode, tof_mode)
    bins = 1 if tof_mode is TofMode.BIN else src.info.num_tof_bins
    for delta in (0, 1, 2, 3, -1, 0):
        other = moved(src, sel, delta)
        np.testing.assert_array_equal(ds.slice(other).data, whole.slice(other).data)
    assert (src.reads, plane_reads(src)) == (bins, bins)


@pytest.mark.parametrize("slice_mode", SINGLE)
def test_playing_tof_bins_or_segments_reads_each_slice_once_even_if_their_segments_do_not_fit(slice_mode):
    src = SinogramCountingSource(LazyTofSource())
    info = src.info
    ds = ProjDataset(src, cache_bytes=2 * 4 * int(np.prod(info.expected_shape(0))))
    sel = initial(src, slice_mode)
    for _ in range(3):
        for k in info.tof_bins:
            ds.slice(sel.with_value(info, "tof", k))
        for s in info.segments:
            ds.slice(sel.with_value(info, "segment", s))
    assert src.reads == 0 and plane_reads(src) <= info.num_tof_bins + info.num_segments


@pytest.mark.parametrize("slice_mode", SINGLE)
def test_a_cached_segment_is_used_instead_of_reading_the_slice(slice_mode):
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=None)
    ds.segment_array(0, TofMode.SUM)
    reads = src.reads
    for tof_mode in TofMode:
        ds.slice(initial(src, slice_mode, tof_mode))
    assert (src.reads, plane_reads(src)) == (reads, 0)


@pytest.mark.parametrize("cache_bytes", [0, None])
@pytest.mark.parametrize("slice_mode", SINGLE)
def test_the_profile_and_the_curves_of_a_reduced_slice_read_nothing_more(slice_mode, cache_bytes):
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes)
    sel = initial(src, slice_mode, TofMode.SUM)
    image = ds.slice(sel)
    curves = ds.tof_slices(sel, image)
    for col in range(3):
        ds.tof_profile(sel.segment, sel.view, sel.axial, col, slice_mode)
    np.testing.assert_allclose(np.sum([c.data for c in curves], axis=0), image.data, rtol=1e-5)
    assert (src.reads, plane_reads(src)) == (0, src.info.num_tof_bins)


@pytest.mark.parametrize("tof_mode", [TofMode.BIN, TofMode.SUM])
@pytest.mark.parametrize("slice_mode", SINGLE)
def test_a_failed_slice_keeps_the_one_on_screen(slice_mode, tof_mode):
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=0)
    sel = initial(src, slice_mode, tof_mode)
    shown = ds.slice(sel).data
    src.fail = True
    for other in (sel.with_value(src.info, "segment", 1), moved(src, sel, 1)):
        with pytest.raises(OSError, match="disk went away"):
            ds.slice(other)
        assert ds.slice(sel).data is shown
    src.fail = False
    other = sel.with_value(src.info, "segment", 1)
    np.testing.assert_array_equal(ds.slice(other).data, ProjDataset(CountingSource(src.inner)).slice(other).data)


@pytest.mark.parametrize("slice_mode", SINGLE)
def test_a_kept_slice_does_not_keep_the_segment_it_was_cut_from(slice_mode):
    class Views(SinogramCountingSource):
        def get_sinogram(self, segment, axial, tof_bin):
            return self.inner.get_segment(segment, tof_bin)[:, axial, :]

        def get_viewgram(self, segment, view, tof_bin):
            return self.inner.get_segment(segment, tof_bin)[view]

    src = Views(LazyTofSource())
    assert ProjDataset(src).slice(initial(src, slice_mode)).data.base is None


def with_header(values: np.ndarray, integer_bytes: int | None = None) -> SinogramCountingSource:
    src = SinogramCountingSource(ArraySource({0: values}))
    src.info = replace(src.info, header=HeaderReport(integer_bytes=integer_bytes))
    return src


COUNTS = np.random.default_rng(0).integers(1, 200, (40, 6, 50))


def test_the_check_for_misread_values_reads_no_segment_if_the_slice_looks_right():
    src = with_header(COUNTS)
    ds, sel = ProjDataset(src), initial(src, SliceMode.SINOGRAM)
    ds.slice(sel)
    assert not ds.looks_misread(sel) and src.reads == 0


@pytest.mark.parametrize("shown", [None, 0, 1], ids=["like the rest", "empty", "one value"])
def test_misread_values_are_found_whatever_the_slice_shown_first_holds(shown):
    values = COUNTS * 256  # small 2-byte counts in the wrong byte order
    if shown is not None:
        values[:, 2] = shown * 256
    src = with_header(values, integer_bytes=2)
    sel = initial(src, SliceMode.SINOGRAM)
    assert sel.axial == 2 and ProjDataset(src).looks_misread(sel)


def test_one_odd_slice_is_no_reason_to_call_the_values_misread():
    values = COUNTS.copy()
    values[:, 2] *= 256
    src = with_header(values, integer_bytes=2)
    assert not ProjDataset(src).looks_misread(initial(src, SliceMode.SINOGRAM))


@pytest.mark.parametrize("cache_bytes", [0, None])
def test_the_check_for_misread_values_does_not_fail_if_only_the_slice_can_be_read(cache_bytes, monkeypatch):
    values = COUNTS.copy()
    values[:, 2] = 0
    src = with_header(values)
    ds, sel = ProjDataset(src, cache_bytes), initial(src, SliceMode.SINOGRAM)
    shown = ds.slice(sel).data

    def truncated(*_args):
        raise RuntimeError("error reading data")

    monkeypatch.setattr(src, "get_segment", truncated)
    assert not ds.looks_misread(sel) and ds.slice(sel).data is shown


def test_a_tangential_slice_still_reads_its_segment():
    src = SinogramCountingSource(small_demo())
    ds = ProjDataset(src)
    ds.slice(initial(src, SliceMode.TANGENTIAL))
    assert (src.reads, plane_reads(src)) == (1, 0)


@pytest.mark.parametrize("cache_bytes", [0, None])
@pytest.mark.parametrize(("first", "then"), [(TofMode.SUM, TofMode.MEAN), (TofMode.MEAN, TofMode.SUM)])
@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_mean_after_sum_and_sum_after_mean_read_nothing(slice_mode, first, then, cache_bytes):
    """Issue #139: for the first slice, after a step to another one (whole segments) and for the global range."""
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes)
    sel = initial(src, slice_mode, first)
    reduce = {TofMode.SUM: np.sum, TofMode.MEAN: np.mean}[then]
    bins = ProjDataset(src.inner)
    for shown in (sel, moved(src, sel, 1)):
        ds.slice(shown)
        reads = (src.reads, plane_reads(src))
        image = ds.slice(shown.with_tof_mode(then))
        assert (src.reads, plane_reads(src)) == reads
        parts = [bins.slice(replace(shown, tof_mode=TofMode.BIN, tof=k)).data for k in src.info.tof_bins]
        np.testing.assert_allclose(image.data, reduce(parts, axis=0, dtype=np.float64), rtol=2e-7)
        assert image.data.dtype == np.float32
    ds.global_range(sel)
    reads = (src.reads, plane_reads(src))
    lo, hi = ds.global_range(sel.with_tof_mode(then))
    assert (src.reads, plane_reads(src)) == reads
    segments = [ds.segment_array(s, then) for s in src.info.segments]
    assert (lo, hi) == (min(s.min() for s in segments), max(s.max() for s in segments))


def test_the_global_range_of_mean_without_finite_values_is_the_default_one():
    src = ArraySource({0: np.full((3, 4, 2, 5), np.nan)})
    ds, sel = ProjDataset(src), Selection.initial(src.info)
    assert [ds.global_range(sel.with_tof_mode(m)) for m in (TofMode.MEAN, TofMode.SUM)] == [(0.0, 1.0)] * 2
