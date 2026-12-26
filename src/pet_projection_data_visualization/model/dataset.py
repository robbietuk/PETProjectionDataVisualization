# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""``ProjDataset``: turns a ``ProjDataSource`` plus a ``Selection`` into slices.

Holds no UI state; the same dataset can answer any number of different selections.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import numpy as np
import numpy.typing as npt

from .cache import ByteBudget, LRUCache
from .header import values_look_misread
from .info import ProjDataInfo, ProjDataSource
from .selection import Selection, SliceMode, TofMode
from .slices import SliceImage, SliceStats, compute_stats, finite_range

DEFAULT_CACHE_BYTES = 1 << 30  # 1 GiB in total for raw segments, Sum/Mean/Max results and sinograms


class ProjDataset:
    """Slices of a ``ProjDataSource``, with caches.

    ``cache_bytes`` bounds the bytes held by all caches together (raw segments, Sum/Mean/Max results and
    the sinograms of hovered TOF profiles); the least recently used entries are dropped first and read
    again when needed. The segment used last and the sinograms of the last TOF profile in it are always
    kept, even if they are larger. ``None`` means no limit: everything read may stay in memory.
    """

    def __init__(self, source: ProjDataSource, cache_bytes: int | None = DEFAULT_CACHE_BYTES) -> None:
        self.source = source
        self.info: ProjDataInfo = source.info
        self.budget = ByteBudget(cache_bytes)
        # (segment, tof_bin) -> array and (segment, tof_mode) -> array; only the bytes are bounded
        self._raw: LRUCache[npt.NDArray[np.float32]] = LRUCache(budget=self.budget)
        self._reduced: LRUCache[npt.NDArray[np.float32]] = LRUCache(budget=self.budget)
        # (segment, axial) -> sinograms of all bins (tof, views, tangential), for cheap per-LOR TOF profiles.
        # One entry, because a profile needs all of them: single ones would evict each other in a small budget.
        self._sinograms: LRUCache[npt.NDArray[np.float32]] = LRUCache(
            max(4, 64 // self.info.num_tof_bins), budget=self.budget
        )
        self._partial: tuple[tuple[int, int], int] | None = None  # (key, bins read) of an incomplete profile
        self._global: dict[TofMode, tuple[float, float]] = {}

    @property
    def cache_bytes(self) -> int | None:
        """The byte budget shared by all caches (None: unlimited)."""
        return self.budget.max_bytes

    @property
    def cached_bytes(self) -> int:
        """Bytes currently held by all caches together."""
        return self.budget.nbytes

    # ---- raw and reduced segments ---------------------------------------------
    def _read_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """One segment from the source, checked but not cached."""
        arr = self.source.get_segment(segment, tof_bin)
        expected = self.info.expected_shape(segment)
        if arr.shape != expected:
            raise ValueError(f"source returned shape {arr.shape} for segment {segment}, expected {expected}")
        return arr

    def _cached_or_read(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """A segment from the cache if it is there (without refreshing it), else read and not cached."""
        arr = self._raw.peek((segment, tof_bin))
        return self._read_segment(segment, tof_bin) if arr is None else arr

    def _stream_segment(self, segment: int, tof_bin: int, before: int | None = None) -> npt.NDArray[np.float32]:
        """As ``_cached_or_read``, and kept as a spare entry if there is room. With ``before`` (a clock tick),
        bins last used earlier make way for it."""
        arr = self._cached_or_read(segment, tof_bin)
        if (segment, tof_bin) not in self._raw:
            if before is not None:
                self.budget.make_room(arr.nbytes, self._raw, before)
            self._raw.keep_spare((segment, tof_bin), arr)
        return arr

    def _start_streaming(self, segment: int) -> int:
        """Mark the cached bins of the segment being viewed as just used. Returns the ``before`` for
        ``_stream_segment`` that lets the bins of other segments, but not its own, make way."""
        start = self.budget.tick()
        for k in self.info.tof_bins:
            self._raw.touch((segment, k))
        return start

    def looks_misread(self, selection: Selection) -> bool:
        """Does the header give a wrong number format or byte order, judging by the values of the selected
        segment? Always False for data without a header."""
        if self.info.header is None:
            return False
        values = self.segment_array(selection.segment, selection.tof_mode, selection.tof)
        return values_look_misread(values, self.info.header.integer_bytes)

    def segment_array(
        self, segment: int, tof_mode: TofMode = TofMode.BIN, tof_bin: int | None = None
    ) -> npt.NDArray[np.float32]:
        """One segment, shape (views, axial, tangential), after TOF selection or reduction.

        It is the one in use from now on: it stays cached until another one is asked for."""
        if tof_bin is None:
            tof_bin = self.info.min_tof
        cache, key = (
            (self._raw, (segment, tof_bin)) if tof_mode is TofMode.BIN else (self._reduced, (segment, tof_mode))
        )
        arr = cache.get(key)
        if arr is not None:
            self._pin(cache, key)
            return arr
        if tof_mode is TofMode.BIN:
            arr = self._read_segment(segment, tof_bin)
        else:
            before = self._start_streaming(segment)
            arr = self._reduce(segment, tof_mode, before)
            # a result costs many reads, a bin only one: drop bins for it, those of other segments first
            if not self.budget.make_room(arr.nbytes, self._raw, before):
                self.budget.make_room(arr.nbytes, self._raw)
        cache.put(key, arr)
        self._pin(cache, key)  # only now: if the read fails, the previous segment stays in use
        return arr

    def _pin(self, cache: LRUCache[npt.NDArray[np.float32]], key: tuple[int, int | TofMode]) -> None:
        """Make ``key`` the segment in use. If it was not, let go of the one before and of the TOF profile
        hovered in it (pinned during playback, its sinograms could push out the bins being played)."""
        if cache.pinned != key:
            self._raw.pinned = self._reduced.pinned = self._sinograms.pinned = None
            cache.pinned = key
        self.budget.enforce()  # what was in use before may not fit now

    def _reduce(self, segment: int, tof_mode: TofMode, before: int | None = None) -> npt.NDArray[np.float32]:
        """Sum, mean or max over the TOF bins of one segment, not cached.

        The bins are streamed: bins already cached are used, the others are read, accumulated and, unless
        there is room for them in the cache, dropped (``before``: see ``_stream_segment``). Next to the
        cache, only the accumulator (float64 for Sum and Mean, so 30+ bins add up without float32
        rounding) and one bin are alive at a time."""
        acc = None
        for k in self.info.tof_bins:
            part = self._stream_segment(segment, k, before)
            if acc is None:
                acc = part.astype(np.float32 if tof_mode is TofMode.MAX else np.float64, copy=True)
            elif tof_mode is TofMode.MAX:
                np.maximum(acc, part, out=acc)
            else:
                acc += part
            del part
        assert acc is not None
        if tof_mode is TofMode.MEAN:
            acc /= self.info.num_tof_bins
        return acc.astype(np.float32, copy=False)  # no copy for Max, already float32

    # ---- slices -----------------------------------------------------------------
    def slice(self, sel: Selection) -> SliceImage:
        if not sel.is_valid_for(self.info):
            raise ValueError(f"selection {sel} is outside the data ranges")
        plane = self._plane(self.segment_array(sel.segment, sel.tof_mode, sel.tof), sel)
        i = self.info
        a_lo, _ = i.axial_range(sel.segment)
        tof_txt = self._tof_title(sel)
        if sel.slice_mode is SliceMode.SINOGRAM:
            return SliceImage(
                plane,
                f"Sinogram  segment {sel.segment}, axial {sel.axial}{tof_txt}",
                "view",
                "tangential",
                i.min_view,
                i.min_tangential,
            )
        if sel.slice_mode is SliceMode.VIEWGRAM:
            return SliceImage(
                plane,
                f"Viewgram  segment {sel.segment}, view {sel.view}{tof_txt}",
                "axial",
                "tangential",
                a_lo,
                i.min_tangential,
            )
        return SliceImage(
            plane,
            f"Tangential slice  segment {sel.segment}, tangential {sel.tangential}{tof_txt}",
            "view",
            "axial",
            i.min_view,
            a_lo,
        )

    def _plane(self, arr: npt.NDArray[np.float32], sel: Selection) -> npt.NDArray[np.float32]:
        """The slice of ``sel`` out of a segment, shape (views, axial, tangential). A view, not a copy."""
        if sel.slice_mode is SliceMode.SINOGRAM:
            return arr[:, sel.axial - self.info.axial_range(sel.segment)[0], :]
        if sel.slice_mode is SliceMode.VIEWGRAM:
            return arr[sel.view - self.info.min_view, :, :]
        return arr[:, :, sel.tangential - self.info.min_tangential]

    def tof_slices(self, sel: Selection, image: SliceImage) -> tuple[SliceImage, ...]:
        """``image`` (the slice of ``sel``) in every TOF bin. Keeping them keeps no segment in memory.
        Sinograms are read one at a time where the source can, not as whole segments. The segment on
        screen stays the one in use."""
        keep = self.tof_slices_are_cheap(sel)
        if sel.slice_mode is SliceMode.SINOGRAM and not (keep and self._sinogram_reader() is None):
            return tuple(replace(image, data=plane) for plane in self._profile_sinograms(sel.segment, sel.axial))
        before = self._start_streaming(sel.segment)
        slices: list[SliceImage] = []
        for k in self.info.tof_bins:
            key = (sel.segment, k)
            arr = self._raw.get(key) if keep else self._stream_segment(*key, before)
            if arr is None:  # all bins fit: keep them like a segment that was asked for, for the next slice
                arr = self._read_segment(*key)
                self._raw.put(key, arr)
            slices.append(replace(image, data=self._plane(arr, sel).copy()))  # the cache may drop the segment
        return tuple(slices)

    def tof_slices_are_cheap(self, sel: Selection, all_segments: bool = False) -> bool:
        """Can ``tof_slices`` be asked for one slice after another (of every segment: ``all_segments``) without
        reading a lot again and again? Not if the TOF bins are too large for the cache together, next to
        what else is in use: the reduction on screen and the sinograms of a TOF profile."""
        if self.cache_bytes is None or (sel.slice_mode is SliceMode.SINOGRAM and self._sinogram_reader() is not None):
            return True
        i = self.info
        arrays = i.num_tof_bins + (sel.tof_mode is not TofMode.BIN)
        values = (
            sum(int(np.prod(i.expected_shape(s))) for s in (i.segments if all_segments else [sel.segment])) * arrays
        )
        values += i.num_tof_bins * i.num_views * i.num_tangential
        return values * np.dtype(np.float32).itemsize <= self.cache_bytes

    def _tof_title(self, sel: Selection) -> str:
        if not self.info.is_tof:
            return ""
        if sel.tof_mode is TofMode.BIN:
            return f", TOF bin {sel.tof}"
        return f", {sel.tof_mode.value.lower()}"

    def stats(self, image: SliceImage) -> SliceStats:
        return compute_stats(image.data)

    def global_range(self, sel: Selection) -> tuple[float, float]:
        """(min, max) of the finite values of the whole data set as displayed in ``sel.tof_mode``:
        for single TOF bins over all segments *and all TOF bins* (so the colour scale stays put while
        stepping or playing through bins); for Sum/Mean/Max over all reduced segments.
        Reads everything once and keeps the result; (0, 1) if there are no finite values."""
        key = sel.tof_mode
        if key not in self._global:
            lo, hi = np.inf, -np.inf
            for s in self.info.segments:
                # streamed, one segment at a time. What is displayed is kept while there is room, so stepping
                # afterwards is cheap; the segment in use stays cached.
                parts = (
                    (self._stream_segment(s, k) for k in self.info.tof_bins)
                    if sel.tof_mode is TofMode.BIN
                    else iter([self._stream_reduction(s, sel.tof_mode)])
                )
                for part in parts:
                    r = finite_range(part)
                    if r is not None:
                        lo, hi = min(lo, r[0]), max(hi, r[1])
            self._global[key] = (lo, hi) if lo <= hi else (0.0, 1.0)
        return self._global[key]

    def _stream_reduction(self, segment: int, tof_mode: TofMode) -> npt.NDArray[np.float32]:
        key = (segment, tof_mode)
        arr = self._reduced.peek(key)
        if arr is None:
            arr = self._reduce(segment, tof_mode)
            self.budget.make_room(arr.nbytes, self._raw)
            self._reduced.keep_spare(key, arr)
        return arr

    def _profile_sinograms(self, segment: int, axial: int) -> npt.NDArray[np.float32]:
        """The sinograms of all TOF bins at one axial position, shape (tof, views, tangential).

        If a read fails, the bins read so far are kept, so trying again does not read them again."""
        i, key = self.info, (segment, axial)
        if self._partial is not None and self._partial[0] != key:
            self._sinograms.drop(self._partial[0])
            self._partial = None
        stack = self._sinograms.get(key)
        done = 0 if stack is None else i.num_tof_bins if self._partial is None else self._partial[1]
        if stack is None:
            stack = np.empty((i.num_tof_bins, i.num_views, i.num_tangential), dtype=np.float32)
            self._sinograms.pinned = None  # the one hovered before may go
            self._sinograms.put(key, stack)
        self._sinograms.pinned = key  # not evicted while hovering in this sinogram
        self.budget.enforce()
        if done < i.num_tof_bins:
            before = self._start_streaming(segment) if self._sinogram_reader() is None else None
            for n in range(done, i.num_tof_bins):
                self._partial = (key, n)
                stack[n] = self._sinogram(segment, axial, i.min_tof + n, before)
            self._partial = None
        return stack

    def _sinogram_reader(self) -> Callable[[int, int, int], npt.ArrayLike] | None:
        # guardlint: ignore[attributes/no-dynamic-access] optional for a source, see ProjDataSource.get_segment
        return getattr(self.source, "get_sinogram", None)

    def _sinogram(self, segment: int, axial: int, tof_bin: int, before: int | None) -> npt.NDArray[np.float32]:
        """One sinogram (views, tangential). Taken from a cached segment if there is one, else read on its
        own when the source can (``get_sinogram``), which is much cheaper than a whole segment."""
        a_lo, _ = self.info.axial_range(segment)
        reader = self._sinogram_reader()
        if reader is None or (segment, tof_bin) in self._raw:
            return self._stream_segment(segment, tof_bin, before)[:, axial - a_lo, :]
        sino = np.asarray(reader(segment, axial, tof_bin), dtype=np.float32)
        expected = (self.info.num_views, self.info.num_tangential)
        if sino.shape != expected:
            raise ValueError(
                f"source returned sinogram shape {sino.shape} for segment {segment}, axial {axial}, expected {expected}"
            )
        return sino

    def tof_profile(self, segment: int, view: int, axial: int, tangential: int) -> npt.NDArray[np.float64]:
        """Counts versus TOF bin for one LOR; length = number of TOF bins."""
        i = self.info
        if segment not in i.axial_ranges:
            raise ValueError(f"segment {segment} is outside {i.min_segment}..{i.max_segment}")
        a_lo, a_hi = i.axial_range(segment)
        # explicit checks: numpy would silently wrap negative indices around
        for name, value, lo, hi in (
            ("view", view, i.min_view, i.max_view),
            ("axial", axial, a_lo, a_hi),
            ("tangential", tangential, i.min_tangential, i.max_tangential),
        ):
            if not lo <= value <= hi:
                raise ValueError(f"{name} {value} is outside {lo}..{hi}")
        v, t = view - i.min_view, tangential - i.min_tangential
        bins = [self._raw.peek((segment, k)) for k in i.tof_bins]
        cached = [b for b in bins if b is not None]
        if len(cached) == len(bins):  # nothing to read: no need for a copy of the sinograms
            return np.array([b[v, axial - a_lo, t] for b in cached], dtype=np.float64)
        return self._profile_sinograms(segment, axial)[:, v, t].astype(np.float64)
