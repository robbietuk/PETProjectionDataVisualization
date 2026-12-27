# SPDX-License-Identifier: Apache-2.0
"""The cache budget of ``ProjDataset`` on large-shaped TOF data (issue #22)."""

import gc
import tracemalloc
import weakref
from collections.abc import Callable
from dataclasses import replace

import numpy as np
import pytest

from fakes import CountingSource, LazyTofSource, SinogramCountingSource, non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.model import ProjDataset, ProjDataSource, Selection, SliceMode, TofMode
from pet_projection_data_visualization.model.cache import ByteBudget, LRUCache
from pet_projection_data_visualization.model.dataset import DEFAULT_CACHE_BYTES

REDUCTIONS = (TofMode.SUM, TofMode.MEAN, TofMode.MAX)


def seg_bytes(src: ProjDataSource) -> int:
    i = src.info
    return i.num_views * i.num_axial(0) * i.num_tangential * 4  # segment 0 is the largest


class _Discard(dict):
    def __setitem__(self, key, value):
        pass


def session(ds: ProjDataset, after_each=lambda: None, keep: bool = True) -> dict:
    """What a user does: play the bins, step through segments, switch modes, hover, lock to the global range.
    Returns every array shown (unless ``keep`` is False), keyed by what was asked, and calls ``after_each``
    after every step."""
    i, shown = ds.info, ({} if keep else _Discard())
    for k in i.tof_bins:
        shown[(0, TofMode.BIN, k)] = ds.segment_array(0, TofMode.BIN, k).copy()
        after_each()
    for s in i.segments:
        shown[(s, TofMode.BIN, i.min_tof)] = ds.segment_array(s, TofMode.BIN, i.min_tof).copy()
        after_each()
    for mode in REDUCTIONS:
        for s in i.segments:
            shown[(s, mode, None)] = ds.segment_array(s, mode).copy()
            after_each()
    for a in range(0, i.num_axial(1), 5):
        shown[("profile", a)] = ds.tof_profile(1, 3, a, 0)
        after_each()
    for mode in (TofMode.BIN, TofMode.SUM):
        shown[("global", mode)] = ds.global_range(Selection.initial(i).with_tof_mode(mode))
        after_each()
    return shown


# ---- ByteBudget / LRUCache -------------------------------------------------------------------
def test_shared_budget_evicts_the_least_recently_used_entry_of_any_cache():
    budget = ByteBudget(300)
    a, b = LRUCache(10, budget=budget), LRUCache(10, budget=budget)
    a.put("a1", np.zeros(100, np.uint8))
    b.put("b1", np.zeros(100, np.uint8))
    a.put("a2", np.zeros(100, np.uint8))
    assert a.get("a1") is not None  # a1 now newer than b1
    b.put("b2", np.zeros(100, np.uint8))
    assert "b1" not in b and "a1" in a and "a2" in a and "b2" in b
    assert budget.nbytes == a.nbytes + b.nbytes == 300


def test_shared_budget_keeps_the_newest_entry_even_if_too_big():
    budget = ByteBudget(150)
    a, b = LRUCache(10, budget=budget), LRUCache(10, budget=budget)
    a.put("a", np.zeros(100, np.uint8))
    b.put("big", np.zeros(1000, np.uint8))
    assert len(a) == 0 and "big" in b and budget.nbytes == 1000
    a.put("a", np.zeros(100, np.uint8))  # and it goes as soon as something newer comes
    assert "big" not in b and budget.nbytes == 100


def test_zero_budget_keeps_only_the_last_entry():
    c = LRUCache(10, max_bytes=0)
    for i in range(3):
        c.put(i, np.zeros(10, np.uint8))
    assert len(c) == 1 and 2 in c


def test_peek_does_not_refresh_an_entry():
    c = LRUCache(2)
    c.put("a", 1)
    c.put("b", 2)
    assert c.peek("a") == 1 and c.peek("missing") is None
    c.put("c", 3)
    assert "a" not in c


def test_budget_arguments_are_checked():
    with pytest.raises(ValueError, match="must be >= 0"):
        ByteBudget(-1)
    with pytest.raises(ValueError, match="not both"):
        LRUCache(2, max_bytes=10, budget=ByteBudget(10))


# ---- ProjDataset -----------------------------------------------------------------------------
def test_default_budget_is_one_gib_for_all_caches_together():
    ds = ProjDataset(small_demo())
    assert ds.cache_bytes == DEFAULT_CACHE_BYTES == 1 << 30
    assert ds._raw.budget is ds._reduced.budget is ds._planes.budget is ds.budget


@pytest.mark.parametrize("segments_in_budget", [0, 1, 3.5, 12])
def test_all_caches_together_stay_within_the_budget(segments_in_budget):
    src = LazyTofSource()
    budget = int(segments_in_budget * seg_bytes(src))
    ds = ProjDataset(src, cache_bytes=budget)
    worst = []

    def check():
        held = ds._raw.nbytes + ds._reduced.nbytes + ds._planes.nbytes
        assert held == ds.cached_bytes
        worst.append(held)
        # within the budget, or only what is in use: the last segment and the last TOF profile
        in_use = len(ds._raw) + len(ds._reduced) <= 1 and len(ds._planes) <= 1
        assert held <= budget or in_use, held

    session(ds, check)
    assert max(worst) > 0


def test_results_are_the_same_with_and_without_a_budget():
    small = session(ProjDataset(LazyTofSource(), cache_bytes=2 * seg_bytes(LazyTofSource())))
    unlimited = session(ProjDataset(LazyTofSource(), cache_bytes=None))
    assert small.keys() == unlimited.keys()
    for key in small:
        np.testing.assert_array_equal(small[key], unlimited[key], err_msg=str(key))


def test_reductions_match_numpy_on_large_tof_data():
    src = LazyTofSource()
    ds = ProjDataset(src, cache_bytes=seg_bytes(src))
    bins = np.stack([src.get_segment(1, k) for k in src.info.tof_bins])
    expected = (bins.sum(axis=0, dtype=np.float64), bins.mean(axis=0, dtype=np.float64), bins.max(axis=0))
    for mode, want in zip(REDUCTIONS, expected, strict=True):
        np.testing.assert_allclose(ds.segment_array(1, mode), want, rtol=1e-6)


def test_a_replaced_dataset_is_freed_without_the_garbage_collector():
    """A reference cycle would keep the arrays of every file opened before (up to a full budget each)."""
    ds = ProjDataset(LazyTofSource())
    session(ds)
    array = weakref.ref(ds.segment_array(0, TofMode.SUM))
    gc.disable()
    try:
        del ds
        assert array() is None
    finally:
        gc.enable()


# ---- spare entries: what was read in passing is kept only while there is room ------------------
def test_spare_entries_are_added_only_if_there_is_room_and_dropped_first():
    c = LRUCache(max_bytes=300)
    c.put("a", np.zeros(100, np.uint8))
    assert c.keep_spare("s1", np.zeros(100, np.uint8)) and c.keep_spare("s2", np.zeros(100, np.uint8))
    assert not c.keep_spare("s3", np.zeros(100, np.uint8)) and "a" in c
    c.get("s1")  # asked for: not spare now
    c.put("b", np.zeros(100, np.uint8))
    assert "s2" not in c and "a" in c and "s1" in c and c.nbytes == 300


def test_room_is_made_only_if_that_is_enough():
    c = LRUCache(max_bytes=400)
    c.put("a", np.zeros(100, np.uint8))
    c.keep_spare("old1", np.zeros(100, np.uint8))
    c.keep_spare("old2", np.zeros(100, np.uint8))
    c.put("b", np.zeros(100, np.uint8))
    now = c.budget.tick()
    c.touch("old2")
    room = c.budget.make_room
    assert not room(100) and not room(400, c, now) and not room(401, c) and len(c) == 4
    assert room(100, c, now) and "old1" not in c and len(c) == 3  # spare ones first
    assert room(300, c, now) and "a" not in c and "b" not in c and "old2" in c  # 100 were free
    assert room(400, c) and len(c) == 0


def test_pinned_entries_are_never_dropped():
    budget = ByteBudget(100)
    a, b = LRUCache(budget=budget), LRUCache(1, budget=budget)
    a.pinned = "a"
    a.put("a", np.zeros(100, np.uint8))
    b.pinned = "b1"
    b.put("b1", np.zeros(100, np.uint8))
    b.put("b2", np.zeros(100, np.uint8))
    assert "a" in a and "b1" in b and "b2" in b
    b.pinned = None
    b.put("b3", np.zeros(100, np.uint8))
    assert "a" in a and "b3" in b and len(b) == 1


def test_a_reduction_keeps_its_bins_only_in_free_room():
    src = CountingSource(LazyTofSource())
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=(n + 6) * seg_bytes(src))
    for segment in (0, 1):  # the bins of segment 0 make way for those of segment 1
        before = src.reads
        for mode in REDUCTIONS:
            ds.segment_array(segment, mode)
        assert src.reads == before + n
    assert ds.cached_bytes <= need(ds.cache_bytes)
    small = ProjDataset(src, cache_bytes=3 * seg_bytes(src))
    viewed = small.segment_array(0, TofMode.BIN, 0)
    small.segment_array(0, TofMode.SUM)
    assert small.segment_array(0, TofMode.BIN, 0) is viewed  # spare bins did not push it out


@pytest.mark.parametrize("before", [None, "play", "reduce"])
def test_stepping_after_a_global_range_does_not_read_again_if_the_results_fit(before):
    src = CountingSource(LazyTofSource(max_segment=2))
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=(n + 1) * seg_bytes(src))
    if before == "play":
        for k in src.info.tof_bins:
            ds.segment_array(0, TofMode.BIN, k)
    elif before == "reduce":
        ds.segment_array(0, TofMode.SUM)
    ds.global_range(Selection.initial(src.info).with_tof_mode(TofMode.SUM))
    reads = src.reads
    for s in src.info.segments:
        ds.segment_array(s, TofMode.SUM)
    assert src.reads == reads
    ds.segment_array(0, TofMode.MEAN)  # its bins do not push out the results
    reads = src.reads
    for s in src.info.segments:
        ds.segment_array(s, TofMode.SUM)
    assert src.reads == reads


@pytest.mark.parametrize(("extra", "rereads"), [(3, 0), (0.5, 3)])  # 0.5: as 33 bins of 30.6 MiB in 1 GiB
def test_reducing_another_segment_after_playback_reads_its_bins_once(extra, rereads):
    src = CountingSource(LazyTofSource())
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=int((n + extra) * seg_bytes(src)))
    for k in src.info.tof_bins:
        ds.segment_array(0, TofMode.BIN, k)
    ds.segment_array(1, TofMode.BIN, 0)
    reads = src.reads
    for mode in REDUCTIONS:
        ds.segment_array(1, mode)
    assert src.reads <= reads + n - 1 + rereads  # each result may take the place of a bin


def test_playback_after_hovering_does_not_read_every_bin_on_every_loop():
    src = SinogramCountingSource(LazyTofSource())
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=(n + 1) * seg_bytes(src))
    ds.segment_array(0, TofMode.BIN, src.info.min_tof)
    ds.tof_profile(0, 0, 5, 0)  # its sinograms are larger than the free room
    for _ in range(4):
        for k in src.info.tof_bins:
            ds.segment_array(0, TofMode.BIN, k)
    assert src.reads == n


def test_global_ranges_of_all_modes_read_the_data_once_if_it_fits():
    src = CountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=None)
    for mode in (TofMode.BIN, *REDUCTIONS):
        ds.global_range(Selection.initial(src.info).with_tof_mode(mode))
    assert src.reads == src.info.num_tof_bins * src.info.num_segments


@pytest.mark.parametrize("source", [LazyTofSource, lambda: LazyTofSource(tof_bins=1, max_segment=12), non_tof_source])
def test_a_second_pass_reads_nothing_if_everything_fits(source: Callable[[], ProjDataSource]):
    src = CountingSource(source())
    ds = ProjDataset(src, cache_bytes=src.info.total_bins * 8)
    modes = REDUCTIONS if src.info.is_tof else (TofMode.BIN,)
    for _ in range(2):
        for mode in modes:
            for s in src.info.segments:
                ds.segment_array(s, mode)
    assert src.reads == src.info.num_tof_bins * src.info.num_segments


# ---- hovering ----------------------------------------------------------------------------------
@pytest.mark.parametrize("segments_in_budget", [0, 0.3, 2, 100])
def test_hovering_reads_each_bin_once_per_sinogram_and_keeps_the_displayed_segment(segments_in_budget):
    src = SinogramCountingSource(LazyTofSource())
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=int(segments_in_budget * seg_bytes(src)))
    shown = ds.segment_array(0, TofMode.SUM)
    src.reads = 0
    for view in range(10):
        ds.tof_profile(0, view, 5, 0)
    assert src.reads == 0 and src.sinogram_reads <= n
    for axial in range(12):
        ds.tof_profile(0, 3, axial, 0)
    assert ds.segment_array(0, TofMode.SUM) is shown and src.reads == 0


@pytest.mark.parametrize("segments_in_budget", [0, 0.3, 2, 100])
@pytest.mark.parametrize("slice_mode", [SliceMode.VIEWGRAM, SliceMode.TANGENTIAL])
def test_hovering_over_other_images_reads_each_bin_once_per_viewgram(slice_mode, segments_in_budget):
    src = SinogramCountingSource(LazyTofSource())
    n = src.info.num_tof_bins
    ds = ProjDataset(src, cache_bytes=int(segments_in_budget * seg_bytes(src)))
    shown = ds.segment_array(0, TofMode.SUM)
    src.reads = 0
    for axial in range(12):
        want = [src.inner.get_segment(0, k)[3, axial, 32 + axial] for k in src.info.tof_bins]
        np.testing.assert_array_equal(ds.tof_profile(0, 3, axial, axial, slice_mode), want)
    assert src.viewgram_reads <= n
    ds.tof_profile(0, 4, 0, 0, slice_mode)
    assert src.viewgram_reads <= 2 * n
    assert src.sinogram_reads == 0 and src.reads == 0 and ds.segment_array(0, TofMode.SUM) is shown


def test_a_viewgram_and_a_sinogram_with_the_same_number_are_not_mixed_up():
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=None)
    for _ in range(2):
        for mode in SliceMode:
            want = [src.inner.get_segment(1, k)[5, 5, 30] for k in src.info.tof_bins]
            np.testing.assert_array_equal(ds.tof_profile(1, 5, 5, -2, mode), want)
    assert src.viewgram_reads == src.sinogram_reads == src.info.num_tof_bins


def test_a_source_with_sinogram_reads_only_is_not_asked_for_whole_segments(monkeypatch):
    src = SinogramCountingSource(LazyTofSource())
    monkeypatch.setattr(src, "get_viewgram", None)
    want = [src.inner.get_segment(0, k)[2, 5, 32] for k in src.info.tof_bins]
    np.testing.assert_array_equal(ProjDataset(src).tof_profile(0, 2, 5, 0, SliceMode.VIEWGRAM), want)
    assert src.reads == 0 and src.sinogram_reads == src.info.num_tof_bins


def test_hovering_back_over_the_last_sinograms_reads_nothing():
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src)
    axials = range(4)  # at least four are kept, however many TOF bins there are
    first = [ds.tof_profile(0, 3, axial, 0) for axial in axials]
    reads = (src.reads, src.sinogram_reads)
    for axial in axials:
        np.testing.assert_array_equal(ds.tof_profile(0, 3, axial, 0), first[axial])
    assert (src.reads, src.sinogram_reads) == reads


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_a_profile_without_sinogram_reads_keeps_the_displayed_segment(slice_mode):
    src = CountingSource(LazyTofSource())  # no get_sinogram: whole segments are read
    ds = ProjDataset(src, cache_bytes=0)
    shown = ds.segment_array(0, TofMode.SUM)
    src.reads = 0
    want = [src.inner.get_segment(0, k)[2, 5, 32] for k in src.info.tof_bins]
    for _ in range(3):
        np.testing.assert_array_equal(ds.tof_profile(0, 2, 5, 0, slice_mode), want)
    assert src.reads == src.info.num_tof_bins and ds.segment_array(0, TofMode.SUM) is shown


def test_a_failing_bin_does_not_make_hovering_read_the_others_again():
    src = SinogramCountingSource(LazyTofSource())
    good, last = src.get_sinogram, src.info.max_tof
    broken = [True]

    def get_sinogram(segment, axial, tof_bin):
        out = good(segment, axial, tof_bin)
        if broken[0] and tof_bin == last:
            raise OSError("truncated")
        return out

    src.get_sinogram = get_sinogram
    ds = ProjDataset(src)
    ds.segment_array(0, TofMode.BIN, 0)
    for view in range(5):
        with pytest.raises(OSError, match="truncated"):
            ds.tof_profile(0, view, 5, 0)
    assert src.sinogram_reads == src.info.num_tof_bins - 1 + 4  # bin 0 is cached; the last is tried again
    with pytest.raises(OSError, match="truncated"):
        ds.tof_profile(0, 0, 6, 0)
    broken[0] = False
    for axial in (5, 6):
        want = [src.inner.get_segment(0, k)[2, axial, 32] for k in src.info.tof_bins]
        np.testing.assert_array_equal(ds.tof_profile(0, 2, axial, 0), want)


def test_a_failing_bin_does_not_make_hovering_over_a_viewgram_read_the_others_again(monkeypatch):
    src = SinogramCountingSource(LazyTofSource())
    good, last, broken = src.get_viewgram, src.info.max_tof, [True]

    def get_viewgram(segment, view, tof_bin):
        out = good(segment, view, tof_bin)
        if broken[0] and tof_bin == last:
            raise OSError("truncated")
        return out

    monkeypatch.setattr(src, "get_viewgram", get_viewgram)
    ds = ProjDataset(src)
    for axial in range(5):
        with pytest.raises(OSError, match="truncated"):
            ds.tof_profile(0, 2, axial, 0, SliceMode.VIEWGRAM)
    assert src.viewgram_reads == src.info.num_tof_bins + 4  # the last is tried again
    broken[0] = False
    want = [src.inner.get_segment(0, k)[2, 5, 32] for k in src.info.tof_bins]
    np.testing.assert_array_equal(ds.tof_profile(0, 2, 5, 0, SliceMode.VIEWGRAM), want)
    assert src.viewgram_reads == src.info.num_tof_bins + 5


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_moving_along_the_views_reads_whole_segments_once_if_the_source_has_nothing_smaller(slice_mode):
    src = CountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=0)
    for view in range(5):
        ds.tof_profile(0, view, 5, 0, slice_mode)
    assert src.reads == src.info.num_tof_bins


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_a_profile_from_a_mix_of_cached_and_read_bins_with_views_that_do_not_start_at_0(slice_mode):
    src = LazyTofSource()
    src.info = replace(src.info, min_view=2, max_view=src.info.max_view + 2)
    ds = ProjDataset(src)
    ds.segment_array(1, TofMode.BIN, 0)
    want = [src.get_segment(1, k)[5, 3, 32] for k in src.info.tof_bins]
    np.testing.assert_array_equal(ds.tof_profile(1, 7, 3, 0, slice_mode), want)


def test_the_overlay_leaves_room_for_the_viewgrams_of_a_profile():
    src = LazyTofSource(tof_bins=3, views=4, rings=24, max_segment=0)  # a viewgram is larger than a sinogram
    room = 3 * seg_bytes(src) + 3 * 24 * src.info.num_tangential * 4
    sel = Selection.initial(src.info).with_slice_mode(SliceMode.VIEWGRAM)
    assert sel.tof_mode is TofMode.BIN
    assert ProjDataset(src, cache_bytes=room).tof_slices_are_cheap(sel)
    assert not ProjDataset(src, cache_bytes=room - 1).tof_slices_are_cheap(sel)


def test_what_was_in_use_is_dropped_when_it_no_longer_fits():
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=seg_bytes(src))
    ds.segment_array(0, TofMode.SUM)
    ds.tof_profile(0, 0, 5, 0)
    assert ds.cached_bytes > need(ds.cache_bytes)  # both are in use
    ds.segment_array(3, TofMode.BIN, 0)
    ds.segment_array(3, TofMode.BIN, 0)
    assert ds.cached_bytes <= need(ds.cache_bytes)


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_changing_segment_releases_the_profile_and_a_failed_read_keeps_the_view(slice_mode):
    src = SinogramCountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=0)
    ds.segment_array(0, TofMode.BIN, 0)
    ds.tof_profile(0, 1, 5, 0, slice_mode)
    src.fail = True
    with pytest.raises(OSError, match="disk went away"):
        ds.segment_array(1, TofMode.BIN, 0)
    ds.segment_array(0, TofMode.BIN, 0)  # still cached
    ds.tof_profile(0, 1, 5, 1, slice_mode)
    src.fail = False
    one = ds.segment_array(1, TofMode.BIN, 0)
    assert ds.cached_bytes == one.nbytes


def test_global_range_keeps_the_segment_being_viewed():
    src = CountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=3 * seg_bytes(src))
    ds.segment_array(0, TofMode.SUM)
    ds.segment_array(0, TofMode.BIN, 2)
    ds.global_range(Selection.initial(src.info))
    ds.global_range(Selection.initial(src.info).with_tof_mode(TofMode.MAX))
    assert ds.cached_bytes <= need(ds.cache_bytes)
    reads = src.reads
    ds.segment_array(0, TofMode.SUM)
    ds.segment_array(0, TofMode.BIN, 2)
    assert src.reads == reads


def test_going_back_to_a_cached_slice_does_not_read_again():
    src = CountingSource(LazyTofSource())
    ds = ProjDataset(src, cache_bytes=4 * seg_bytes(src))
    sel = Selection.initial(src.info)
    first = ds.slice(sel).data.copy()
    ds.segment_array(1, TofMode.BIN, src.info.min_tof)
    ds.segment_array(0, TofMode.SUM)
    reads = src.reads
    np.testing.assert_array_equal(ds.slice(sel).data, first)
    ds.segment_array(0, TofMode.SUM)
    assert src.reads == reads


def test_memory_stays_under_the_budget_with_large_fake_data():
    """Measured with tracemalloc (numpy reports its buffers to it): over a whole session the peak is the
    budget plus the working arrays of one reduction (float64 accumulator, one bin, the float32 result)."""
    src = LazyTofSource(tof_bins=33, views=96, tangential=129, rings=32, max_segment=4)
    one = seg_bytes(src)
    budget = 4 * one
    ds = ProjDataset(src, cache_bytes=budget)
    tracemalloc.start()
    try:
        base = tracemalloc.get_traced_memory()[0]
        session(ds, keep=False)
        peak = tracemalloc.get_traced_memory()[1] - base
    finally:
        tracemalloc.stop()
    assert ds.cached_bytes <= budget
    # 2 (float64 accumulator) + 1 (bin being added) + 1 (result) + 1 (the fake's workspace)
    # + 1 (the copy ``session`` makes)
    assert peak <= budget + 6 * one, (peak / one, budget / one)
    # and far below what all TOF bins of one segment would take (33 segments' worth)
    assert peak < src.info.num_tof_bins * one / 2
