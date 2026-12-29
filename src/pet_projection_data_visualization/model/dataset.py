# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""``ProjDataset``: turns a ``ProjDataSource`` plus a ``Selection`` into slices.

Holds no UI state; the same dataset can answer any number of different selections.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Generator, Iterable
from dataclasses import replace

import numpy as np
import numpy.typing as npt

from .cache import ByteBudget, LRUCache
from .header import values_look_misread
from .info import ProjDataInfo, ProjDataSource
from .selection import Selection, SliceMode, TofMode
from .slices import SliceImage, SliceStats, compute_stats, finite_range

_log = logging.getLogger(__name__)

_PlaneReader = Callable[[int, int, int], npt.ArrayLike]  # (segment, axial or view, TOF bin) -> values
_PlaneKey = tuple[int, bool, int]  # (segment, False, axial) for sinograms, (segment, True, view) for viewgrams
_SliceKey = tuple[_PlaneKey, int | TofMode]  # a sinogram or viewgram in one TOF bin or reduction

DEFAULT_CACHE_BYTES = 1 << 30  # 1 GiB in total for segments, Sum/Max results, slices and TOF profiles

_ENOUGH_COUNTS = 1000  # non-zero values in a slice that show whether the header describes them


def _stored(sel: Selection) -> Selection:
    """The selection whose values are read and kept for ``sel``: Mean is worked out from Sum when it is shown."""
    return sel.with_tof_mode(TofMode.SUM) if sel.tof_mode is TofMode.MEAN else sel


class _Reduction:
    """Sum or max over TOF bins, added one at a time. The Sum is kept in float64, so 30+ bins add up without
    float32 rounding."""

    def __init__(self, tof_mode: TofMode) -> None:
        self._is_max = tof_mode is TofMode.MAX
        self._acc: npt.NDArray[np.floating] | None = None

    def add(self, part: npt.NDArray[np.float32]) -> None:
        if self._acc is None:
            self._acc = part.astype(np.float32 if self._is_max else np.float64, copy=True)
        elif self._is_max:
            np.maximum(self._acc, part, out=self._acc)
        else:
            self._acc += part

    def result(self) -> npt.NDArray[np.float32]:
        assert self._acc is not None
        return self._acc.astype(np.float32, copy=False)  # no copy for Max, already float32


class ProjDataset:
    """Slices of a ``ProjDataSource``, with caches.

    Mean is Sum divided by the number of TOF bins, so only Sum is read and kept for both.

    ``cache_bytes`` bounds the bytes held by all caches together (raw segments, Sum/Max results,
    slices read on their own and the planes, sinograms or viewgrams, of hovered TOF profiles); the least recently
    used entries are dropped first and read again when needed. The segment or slice used last and the planes of
    the last TOF profile in it are always kept, even if they are larger. ``None`` means no limit: everything read may stay in memory.
    """

    def __init__(self, source: ProjDataSource, cache_bytes: int | None = DEFAULT_CACHE_BYTES) -> None:
        self.source = source
        self.budget = ByteBudget(cache_bytes)
        # (segment, tof_bin) -> array and (segment, Sum or Max) -> array; only the bytes are bounded
        # guardlint: ignore[attributes/no-dynamic-access] optional for a source, see ProjDataSource.get_segment
        in_memory = bool(getattr(source, "in_memory", False))
        self._raw: LRUCache[npt.NDArray[np.float32]] = LRUCache(budget=self.budget, counted=not in_memory)
        self._reduced: LRUCache[npt.NDArray[np.float32]] = LRUCache(budget=self.budget)
        # The sinograms (tof, views, tangential) or viewgrams (tof, axial, tangential) of all bins, for cheap per-LOR
        # TOF profiles. One entry, because a profile needs all of them: single ones would evict each other in a
        # small budget.
        self._planes: LRUCache[npt.NDArray[np.float32]] = LRUCache(
            max(4, 64 // self.info.num_tof_bins), budget=self.budget
        )
        self._slices: LRUCache[npt.NDArray[np.float32]] = LRUCache(budget=self.budget)  # _SliceKey -> 2D array
        self._last_slice: _SliceKey | None = None  # the sinogram or viewgram shown last
        self._partial: tuple[_PlaneKey, int] | None = None  # (key, bins read) of an incomplete profile
        self._global: dict[TofMode, tuple[float, float]] = {}  # not for Mean; (inf, -inf) without finite values

    @property
    def info(self) -> ProjDataInfo:
        """What the source says now: reading may have shown that counts are rounded."""
        return self.source.info

    @property
    def cache_bytes(self) -> int | None:
        """The byte budget shared by all caches (None: unlimited)."""
        return self.budget.max_bytes

    @property
    def cached_bytes(self) -> int:
        """Bytes currently held by all caches together."""
        return self.budget.nbytes

    def drop_unused(self) -> None:
        """Free the caches except for what is in use: the segment or slice asked for last and the planes of the
        TOF profile hovered in it. The rest is read again when needed."""
        self.budget.drop_unpinned()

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
        """Does the header give a wrong number format or byte order, judging by the values of the selected slice?
        If they are few, all the same or look misread, its whole segment decides, unless that cannot be read.
        Always False for data without a header."""
        if self.info.header is None:
            return False
        values = self.slice(selection).data
        misread = values_look_misread(values, self.info.header.integer_bytes)
        counts = values[np.isfinite(values) & (values != 0)]
        if not misread and counts.size >= _ENOUGH_COUNTS and counts.min() < counts.max():
            return False
        try:
            values = self.segment_array(selection.segment, selection.tof_mode, selection.tof)
        except Exception:  # noqa: BLE001 - the slice on screen is fine; the first step to another one says why
            _log.warning("Segment %s cannot be read whole to check its values", selection.segment, exc_info=True)
            return misread
        return values_look_misread(values, self.info.header.integer_bytes)

    def segment_array(
        self, segment: int, tof_mode: TofMode = TofMode.BIN, tof_bin: int | None = None
    ) -> npt.NDArray[np.float32]:
        """One segment, shape (views, axial, tangential), after TOF selection or reduction.

        It is the one in use from now on: it stays cached until another one is asked for. For Mean that is
        the Sum, and the result is a new array each time."""
        if tof_mode is TofMode.MEAN:
            total = self.segment_array(segment, TofMode.SUM)
            return np.divide(total, self.info.num_tof_bins, dtype=np.float32)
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

    def _pin(
        self,
        cache: LRUCache[npt.NDArray[np.float32]],
        key: tuple[int, int | TofMode] | _SliceKey,
        planes: _PlaneKey | None = None,
    ) -> None:
        """Make ``key`` the segment or slice in use. If it was not, let go of the one before and of the TOF profile
        hovered in it (pinned during playback, its planes could push out the bins being played), unless that
        profile is of ``planes``."""
        if cache.pinned != key:
            self._raw.pinned = self._reduced.pinned = self._slices.pinned = None
            if self._planes.pinned != planes:
                self._planes.pinned = None
            cache.pinned = key
        self.budget.enforce()  # what was in use before may not fit now

    def _reduce(self, segment: int, tof_mode: TofMode, before: int | None = None) -> npt.NDArray[np.float32]:
        """Sum or max over the TOF bins of one segment, not cached.

        The bins are streamed: bins already cached are used, the others are read, accumulated and, unless
        there is room for them in the cache, dropped (``before``: see ``_stream_segment``)."""
        return self._combine((self._stream_segment(segment, k, before) for k in self.info.tof_bins), tof_mode)

    def _combine(self, bins: Iterable[npt.NDArray[np.float32]], tof_mode: TofMode) -> npt.NDArray[np.float32]:
        """Sum or max of ``bins``, one array per TOF bin. Only the result so far and one bin are alive at a time."""
        reduction = _Reduction(tof_mode)
        for part in bins:
            reduction.add(part)
            del part
        return reduction.result()

    # ---- slices -----------------------------------------------------------------
    def slice(self, sel: Selection) -> SliceImage:
        if not sel.is_valid_for(self.info):
            raise ValueError(f"selection {sel} is outside the data ranges")
        plane = self._slice_values(_stored(sel))
        i = self.info
        if sel.tof_mode is TofMode.MEAN:
            plane = np.divide(plane, i.num_tof_bins, dtype=np.float32)
        a_lo, _ = i.axial_range(sel.segment)
        if sel.slice_mode is SliceMode.SINOGRAM:
            return SliceImage(
                plane,
                "view",
                "tangential",
                i.min_view,
                i.min_tangential,
            )
        if sel.slice_mode is SliceMode.VIEWGRAM:
            return SliceImage(
                plane,
                "axial",
                "tangential",
                a_lo,
                i.min_tangential,
            )
        return SliceImage(
            plane,
            "view",
            "axial",
            i.min_view,
            a_lo,
        )

    def _slice_values(self, sel: Selection) -> npt.NDArray[np.float32]:
        """The values of ``sel`` (not Mean, see ``_stored``), read on their own if the source can and nothing larger is cached.

        Only the first slice of a segment is: whoever moves on to another one in the same TOF bin or reduction
        gets the whole segment. All its slices one by one can take many times as long, depending on the
        order of the values in the file."""
        by_view = sel.slice_mode is SliceMode.VIEWGRAM
        reader = self._viewgram_reader() if by_view else self._sinogram_reader()
        if sel.slice_mode is SliceMode.TANGENTIAL or reader is None:
            self._last_slice = None
            return self._plane(self.segment_array(sel.segment, sel.tof_mode, sel.tof), sel)
        planes: _PlaneKey = (sel.segment, by_view, sel.view if by_view else sel.axial)
        tof = sel.tof if sel.tof_mode is TofMode.BIN else sel.tof_mode
        key: _SliceKey = (planes, tof)
        whole = (sel.segment, tof) in (self._raw if sel.tof_mode is TofMode.BIN else self._reduced)
        values = None if whole else self._slices.get(key)
        if values is None:
            last = self._last_slice
            if whole or (last is not None and last != key and (last[0][:2], last[1]) == (planes[:2], tof)):
                values = self._plane(self.segment_array(sel.segment, sel.tof_mode, sel.tof), sel)
                self._last_slice = key
                return values
            values = self._read_slice(planes, tof, reader)
            self._slices.put(key, values)
        self._pin(self._slices, key, planes)  # only now: if the read fails, the previous one stays in use
        self._last_slice = key
        return values

    def _read_slice(self, key: _PlaneKey, tof: int | TofMode, reader: _PlaneReader) -> npt.NDArray[np.float32]:
        """One sinogram or viewgram in one TOF bin or reduction, not cached. For a reduction the TOF bins are kept
        as those of a TOF profile, so hovering over the slice reads nothing."""
        if isinstance(tof, TofMode):
            return self._combine(self._profile_planes(*key), tof)
        if (bins := self._known_planes(key)) is not None:
            plane: npt.NDArray[np.float32] = bins[
                tof - self.info.min_tof
            ].copy()  # a view would keep all bins in memory
            return plane
        plane = self._profile_plane(reader, key, tof, None)
        return plane if plane.base is None else plane.copy()  # a view may keep a whole segment in memory

    def _plane(self, arr: npt.NDArray[np.float32], sel: Selection) -> npt.NDArray[np.float32]:
        """The slice of ``sel`` out of a segment, shape (views, axial, tangential). A view, not a copy."""
        if sel.slice_mode is SliceMode.SINOGRAM:
            return arr[:, sel.axial - self.info.axial_range(sel.segment)[0], :]
        if sel.slice_mode is SliceMode.VIEWGRAM:
            return arr[sel.view - self.info.min_view, :, :]
        return arr[:, :, sel.tangential - self.info.min_tangential]

    def tof_slices(self, sel: Selection, image: SliceImage) -> tuple[SliceImage, ...]:
        """``image`` (the slice of ``sel``) in every TOF bin. Keeping them keeps no segment in memory.
        Sinograms are read one at a time where the source can, not as whole segments. Viewgrams come from whole
        segments, which are kept for the next slice if all fit, unless the slice of a reduction was read on its
        own: then its TOF bins are in memory. The segment on screen stays the one in use."""
        sel = _stored(sel)
        keep = self.tof_slices_are_cheap(sel)
        planes = None
        if sel.slice_mode is SliceMode.VIEWGRAM:
            if not keep or (sel.tof_mode is not TofMode.BIN and (sel.segment, sel.tof_mode) not in self._reduced):
                planes = self._known_planes((sel.segment, True, sel.view))
        elif sel.slice_mode is SliceMode.SINOGRAM and not (keep and self._sinogram_reader() is None):
            planes = self._profile_planes(sel.segment, False, sel.axial)
        if planes is not None:
            return tuple(replace(image, data=plane) for plane in planes)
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
        what else is in use: the reduction on screen and the planes of a TOF profile."""
        if self.cache_bytes is None or (sel.slice_mode is SliceMode.SINOGRAM and self._sinogram_reader() is not None):
            return True
        i = self.info
        arrays = i.num_tof_bins + (sel.tof_mode is not TofMode.BIN)
        segments = i.segments if all_segments else [sel.segment]
        values = sum(int(np.prod(i.expected_shape(s))) for s in segments) * arrays
        values += i.num_tof_bins * max(i.num_views, *(i.num_axial(s) for s in segments)) * i.num_tangential
        return values * np.dtype(np.float32).itemsize <= self.cache_bytes

    def stats(self, image: SliceImage) -> SliceStats:
        return compute_stats(image.data)

    def global_range(self, sel: Selection) -> tuple[float, float]:
        """(min, max) of the finite values of the whole data set as displayed in ``sel.tof_mode``:
        for single TOF bins over all segments *and all TOF bins* (so the colour scale stays put while
        stepping or playing through bins); for Sum/Mean/Max over all reduced segments.
        Reads everything once and keeps the result; (0, 1) if there are no finite values."""
        for _ in self.global_range_steps(sel):
            pass
        lo, hi = self._global[_stored(sel).tof_mode]
        if lo > hi:
            return 0.0, 1.0
        if sel.tof_mode is TofMode.MEAN:  # rounded like the values of a slice, so that they lie within the range
            n = self.info.num_tof_bins
            return float(np.float32(lo / n)), float(np.float32(hi / n))
        return lo, hi

    def global_range_steps(self, sel: Selection) -> Generator[float, None, None]:
        """The work of ``global_range``, for a caller with other things to do in between: each step reads at most
        one segment in one TOF bin and yields the part done, up to 1. After the last one ``global_range`` returns
        at once. Steps left unfinished keep no result; other slices may be read between them."""
        key = _stored(sel).tof_mode
        if key in self._global:
            return
        lo, hi = np.inf, -np.inf
        i = self.info
        done, total = 0, sum(i.num_axial(s) for s in i.segments) * i.num_tof_bins
        for s in i.segments:
            end = done + i.num_axial(s) * i.num_tof_bins
            for values in self._displayed_steps(s, key):
                r = None if values is None else finite_range(values)
                if r is not None:
                    lo, hi = min(lo, r[0]), max(hi, r[1])
                del values
                done += i.num_axial(s)
                yield done / total
            done = end  # a reduction in memory was one step
        self._global[key] = lo, hi

    def _displayed_steps(
        self, segment: int, tof_mode: TofMode
    ) -> Generator[npt.NDArray[np.float32] | None, None, None]:
        """What is displayed of ``segment``: every TOF bin, or their reduction, and None after each bin before it is
        complete. Streamed: kept while there is room, so stepping afterwards is cheap; the segment in use stays cached."""
        if tof_mode is TofMode.BIN:
            for k in self.info.tof_bins:
                yield self._stream_segment(segment, k)
            return
        key = (segment, tof_mode)
        arr = self._reduced.peek(key)
        if arr is None:
            reduction = _Reduction(tof_mode)
            for k in self.info.tof_bins:
                reduction.add(self._stream_segment(segment, k))
                if k < self.info.max_tof:
                    yield None
            arr = reduction.result()
            del reduction
            self.budget.make_room(arr.nbytes, self._raw)
            self._reduced.keep_spare(key, arr)
        yield arr

    def _profile_planes(self, segment: int, by_view: bool, index: int) -> npt.NDArray[np.float32]:
        """The sinograms at axial position ``index`` or, ``by_view``, the viewgrams of view ``index`` of all TOF
        bins, shape (tof, views or axial, tangential).

        If a read fails, the bins read so far are kept, so trying again does not read them again."""
        i, key = self.info, (segment, by_view, index)
        if self._partial is not None and self._partial[0] != key:
            self._planes.drop(self._partial[0])
            self._partial = None
        stack = self._planes.get(key)
        done = 0 if stack is None else i.num_tof_bins if self._partial is None else self._partial[1]
        if stack is None:
            rows = i.num_axial(segment) if by_view else i.num_views
            stack = np.empty((i.num_tof_bins, rows, i.num_tangential), dtype=np.float32)
            self._planes.pinned = None  # the one hovered before may go
            self._planes.put(key, stack)
        self._planes.pinned = key  # not evicted while hovering in this plane
        self.budget.enforce()
        if done < i.num_tof_bins:
            reader = self._viewgram_reader() if by_view else self._sinogram_reader()
            before = self._start_streaming(segment) if reader is None else None
            for n in range(done, i.num_tof_bins):
                self._partial = (key, n)
                stack[n] = self._profile_plane(reader, key, i.min_tof + n, before)
            self._partial = None
        return stack

    def _known_planes(self, key: _PlaneKey) -> npt.NDArray[np.float32] | None:
        """What ``_profile_planes`` returns for ``key`` if all its bins are in memory, else None."""
        return None if self._partial is not None and self._partial[0] == key else self._planes.peek(key)

    def _sinogram_reader(self) -> _PlaneReader | None:
        # guardlint: ignore[attributes/no-dynamic-access] optional for a source, see ProjDataSource.get_segment
        return getattr(self.source, "get_sinogram", None)

    def _viewgram_reader(self) -> _PlaneReader | None:
        # guardlint: ignore[attributes/no-dynamic-access] optional for a source, see ProjDataSource.get_segment
        return getattr(self.source, "get_viewgram", None)

    def _profile_plane(
        self, reader: _PlaneReader | None, key: _PlaneKey, tof_bin: int, before: int | None
    ) -> npt.NDArray[np.float32]:
        """One sinogram (views, tangential) or viewgram (axial, tangential). Taken from a cached segment if there
        is one, else read on its own with ``reader``, which is much cheaper than a whole segment."""
        segment, by_view, index = key
        i = self.info
        if reader is None or (segment, tof_bin) in self._raw:
            arr = self._stream_segment(segment, tof_bin, before)
            return arr[index - i.min_view] if by_view else arr[:, index - i.axial_range(segment)[0]]
        plane = np.asarray(reader(segment, index, tof_bin), dtype=np.float32)
        expected = (i.num_axial(segment) if by_view else i.num_views, i.num_tangential)
        if plane.shape != expected:
            what, axis = ("viewgram", "view") if by_view else ("sinogram", "axial")
            raise ValueError(
                f"source returned {what} shape {plane.shape} for segment {segment}, {axis} {index}, expected {expected}"
            )
        return plane

    def tof_profile(
        self, segment: int, view: int, axial: int, tangential: int, slice_mode: SliceMode = SliceMode.SINOGRAM
    ) -> npt.NDArray[np.float64]:
        """Counts versus TOF bin for one LOR; length = number of TOF bins.

        ``slice_mode`` is that of the image the LOR is picked in. It only decides what is read and kept for the
        next LOR: the sinograms of all bins, or for the other two images the viewgrams if the source can read them. In a viewgram those hold
        every LOR of the image. A tangential slice has one row per view, and a viewgram is a quicker read than a
        sinogram for the usual order of the values in a file."""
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
        if len(cached) == len(bins):  # nothing to read: no need for a copy of the planes
            return np.array([b[v, axial - a_lo, t] for b in cached], dtype=np.float64)
        by_view = slice_mode is not SliceMode.SINOGRAM and self._viewgram_reader() is not None
        planes = self._profile_planes(segment, by_view, view if by_view else axial)
        return planes[:, axial - a_lo if by_view else v, t].astype(np.float64)
