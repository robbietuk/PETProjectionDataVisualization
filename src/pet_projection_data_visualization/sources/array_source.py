# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Source backed by numpy arrays and ``.npy``/``.npz`` files (no STIR needed)."""

from __future__ import annotations

import os
import re
import zipfile
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import numpy.typing as npt

from ..model.file_types import ARRAY_FILE_TYPES, NUMPY_ARCHIVE, NUMPY_ARRAY
from ..model.geometry import ScannerGeometry
from ..model.info import ProjDataInfo


def standard_segment_sequence(num_segments: int) -> list[int]:
    """STIR's ``ProjData::standard_segment_sequence`` for a symmetric range: 0, 1, -1, 2, -2, ...
    (an even count ends on a positive segment, as STIR does when the range is -k..k+1)."""
    seq, n = [0], 1
    while len(seq) < num_segments:
        seq.append(n)
        if len(seq) < num_segments:
            seq.append(-n)
        n += 1
    return seq[:num_segments]


_MAX_EXACT_COUNT = 2**24  # float32 holds every whole number up to here


_REFUSED_KINDS = {
    "c": "complex numbers",
    "M": "dates or times",
    "m": "dates or times",
    "U": "text",
    "S": "text",
    "O": "Python objects",  # also whole numbers of 2**64 or more, which no numpy integer type holds
}


def _holds_mask(values: npt.ArrayLike) -> bool:
    """Is this a masked array, or a (nested) list with one in it?"""
    return isinstance(values, np.ma.MaskedArray) or (
        isinstance(values, (list, tuple)) and any(_holds_mask(part) for part in values)
    )


def _as_array(values: npt.ArrayLike) -> npt.NDArray[np.generic]:
    """``np.asarray``, but masks are kept, also those of masked arrays in a (nested) list."""
    if isinstance(values, np.ma.MaskedArray):
        return values
    if isinstance(values, (list, tuple)) and _holds_mask(values):
        return np.ma.stack([_as_array(part) for part in values])
    return np.asarray(values)


def _to_float32(original: npt.NDArray[np.generic], seg: int, copy: bool) -> npt.NDArray[np.float32]:
    """Convert to the type that the viewer shows, or raise if that would show something else than the data.
    Masked values become NaN. ``copy``: return a new array even if ``original`` has that type already."""
    dtype = original.dtype
    if dtype.kind not in "biuf":
        what = _REFUSED_KINDS.get(dtype.kind, f"values of type {dtype.name}")
        raise TypeError(f"segment {seg}: holds {what}, but only true/false, whole and real numbers can be shown")
    mask = np.ma.getmask(original)
    masked = bool(np.any(mask))
    original = np.asarray(original)
    with np.errstate(over="ignore"):  # checked below
        converted = original.astype(np.float32, copy=copy or masked)  # never write NaN into the caller's array
    if masked:
        converted[mask] = np.nan  # before the check: what a mask hides need not fit
    if dtype.kind == "f" and not np.can_cast(dtype, np.float32):
        for index in np.ndindex(converted.shape[:2]):  # in small parts, to need little extra memory
            if np.any(np.isinf(converted[index]) & np.isfinite(original[index])):
                limit = np.finfo(np.float32).max
                raise ValueError(f"segment {seg}: holds values beyond ±{limit:.1e}, the largest that can be shown")
    return converted


_ZIP_STARTS = (b"PK\x03\x04", b"PK\x05\x06")  # the second one is an archive without entries


def _refuse_other_file(path: Path, suffix: str) -> None:
    """Raise if ``path`` does not hold what its name says. numpy calls many such files pickled data, and advises to
    load them in an unsafe way."""
    with path.open("rb") as file:
        start = file.read(len(np.lib.format.MAGIC_PREFIX))
    if suffix == NUMPY_ARRAY:
        as_named = start == np.lib.format.MAGIC_PREFIX
    else:  # an archive that was cut off has lost the list of its entries, at the end
        as_named = start.startswith(_ZIP_STARTS) and zipfile.is_zipfile(path)
    if not as_named:
        raise ValueError(f"{path.name} is not a numpy {suffix} file, or it is damaged")


def _rounds_large_counts(original: npt.NDArray[np.generic], converted: npt.NDArray[np.float32]) -> bool:
    """Did the conversion to float32 change a value beyond ``_MAX_EXACT_COUNT``?

    Smaller values with decimals are rounded too, but by far less than one count.
    """
    dtype = original.dtype
    if dtype.kind not in "iuf" or np.can_cast(dtype, np.float32):
        return False
    # float32 can round an integer up to one more than its type holds, which cannot be converted back
    limit = float(np.iinfo(dtype.str).max) if dtype.kind in "iu" else np.inf
    for index in np.ndindex(converted.shape[:2]):  # one TOF bin and view at a time, to need little extra memory
        before, after = original[index], converted[index]
        large = np.isfinite(after) & (np.abs(after) >= _MAX_EXACT_COUNT)
        if not large.any():
            continue
        exact, rounded = before[large], after[large]
        too_large = rounded >= limit
        back = np.where(too_large, 0, rounded).astype(dtype)
        beyond = (exact > _MAX_EXACT_COUNT) | (exact < -_MAX_EXACT_COUNT)
        if np.any(beyond & (too_large | (back != exact))):
            return True
    return False


_AXES = ("TOF bins", "views", "axial positions", "tangential positions")


class ArraySource:
    """Projection data held in numpy arrays.

    ``segments`` maps segment number -> array of shape ``(views, axial, tangential)``
    (non-TOF) or ``(tof, views, axial, tangential)``. All segments must agree on
    views, tangential positions and number of TOF bins. ``min_tof`` is the number of the first TOF bin.
    The masked values of a numpy masked array are shown as NaN.

    The arrays are copied, so changing them later does not change the data shown. ``copy=False`` saves that
    memory for arrays that are float32 already, and leaves a memory-mapped one on disk; they must then not be
    changed while they are shown.
    """

    def __init__(
        self,
        segments: Mapping[int, npt.ArrayLike],
        name: str = "array data",
        extra: dict[str, str] | None = None,
        geometry: ScannerGeometry | None = None,
        min_tof: int = 0,
        *,
        copy: bool = True,
    ) -> None:
        if not segments:
            raise ValueError("need at least one segment")
        self._data: dict[int, npt.NDArray[np.float32]] = {}
        rounded = False
        masked = 0
        for seg, values in segments.items():
            original = _as_array(values)
            if original.ndim == 3:
                original = original[np.newaxis]
            if original.ndim != 4:
                raise ValueError(f"segment {seg}: expected 3D or 4D array, got {original.ndim}D")
            arr = _to_float32(original, seg, copy)
            self._data[int(seg)] = arr
            rounded = rounded or _rounds_large_counts(np.asarray(original), arr)
            masked += int(np.count_nonzero(np.ma.getmask(original)))

        keys = sorted(self._data)
        ref = self._data[keys[0]]
        for seg in keys:
            a = self._data[seg]
            empty = [f"0 {axis}" for axis, size in zip(_AXES, a.shape, strict=True) if size == 0]
            if empty:
                raise ValueError(f"segment {seg} is empty: its array has {' and '.join(empty)}")
            if a.shape[0] != ref.shape[0] or a.shape[1] != ref.shape[1] or a.shape[3] != ref.shape[3]:
                raise ValueError(
                    f"segment {seg} has shape {a.shape}, inconsistent with segment {keys[0]} {ref.shape} "
                    "(TOF bins, views and tangential positions must match)"
                )
        extra = dict(extra or {})
        if rounded:
            extra["rounded"] = f"some counts above {_MAX_EXACT_COUNT:,}"
        if masked:
            extra["masked"] = f"{masked:,} {'bin' if masked == 1 else 'bins'}, shown as NaN"
        n_tof, n_view, _, n_tang = (int(n) for n in ref.shape)
        self.info = ProjDataInfo(
            name=name,
            min_segment=keys[0],
            max_segment=keys[-1],
            min_view=0,
            max_view=n_view - 1,
            # STIR convention: tangential positions are centred on zero
            min_tangential=-(n_tang // 2),
            max_tangential=-(n_tang // 2) + n_tang - 1,
            axial_ranges={s: (0, self._data[s].shape[2] - 1) for s in keys},
            min_tof=min_tof,
            max_tof=min_tof + n_tof - 1,
            extra=extra,
            geometry=geometry,
        )
        if keys != list(range(keys[0], keys[-1] + 1)):
            raise ValueError(f"segment numbers must be contiguous, got {keys}")

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        arr = self._data[segment]
        return arr[tof_bin - self.info.min_tof, ...]

    def get_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        a_lo, _ = self.info.axial_range(segment)
        return self._data[segment][tof_bin - self.info.min_tof, :, axial - a_lo, :]

    def get_viewgram(self, segment: int, view: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._data[segment][tof_bin - self.info.min_tof, view - self.info.min_view, ...]

    # ---- STIR's own numpy export --------------------------------------------
    @classmethod
    def from_stir_as_array(
        cls,
        data: npt.ArrayLike,
        axial_counts: npt.ArrayLike,
        segment_numbers: npt.ArrayLike | None = None,
        name: str = "array data",
        extra: dict[str, str] | None = None,
        *,
        copy: bool = True,
    ) -> ArraySource:
        """Split the array returned by STIR's ``ProjData.as_array()`` into segments.

        That array is ``(tof, sinograms, views, tangential)`` (3D without the TOF axis in old STIR
        versions), where the sinogram axis holds all segments one after another in STIR's
        ``standard_segment_sequence`` order (0, 1, -1, 2, -2, ...), each segment ``(axial, view, tang)``.
        ``axial_counts`` gives the number of axial positions of each segment in that same order;
        ``segment_numbers`` overrides the order (needed only for non-symmetric segment ranges).
        The TOF bins get STIR's numbers, which are centred on 0: -2..2 for five bins, -2..1 for four.
        ``copy`` is as for the class.
        """
        arr = _as_array(data)  # __init__ checks the values and converts them to float32
        if arr.ndim == 3:
            arr = arr[np.newaxis]
        if arr.ndim != 4:
            raise ValueError(f"STIR as_array data must be 3D or 4D, got {arr.ndim}D")
        counts = [int(c) for c in np.atleast_1d(axial_counts)]
        if any(c < 1 for c in counts):
            raise ValueError(f"axial counts must be positive, got {counts}")
        segs = (
            standard_segment_sequence(len(counts))
            if segment_numbers is None
            else [int(s) for s in np.atleast_1d(segment_numbers)]
        )
        if len(segs) != len(counts):
            raise ValueError(f"{len(segs)} segment numbers but {len(counts)} axial counts")
        repeated = next((s for s in segs if segs.count(s) > 1), None)
        if repeated is not None:
            raise ValueError(f"segment {repeated} is given more than once in the segment numbers {segs}")
        if sum(counts) != arr.shape[1]:
            raise ValueError(
                f"axial counts add up to {sum(counts)} sinograms, but the array has "
                f"{arr.shape[1]} (shape {arr.shape}: expected (tof, sinograms, views, tangential))"
            )
        segments: dict[int, npt.NDArray[np.generic]] = {}
        start = 0
        for seg, n in zip(segs, counts, strict=True):
            # (tof, axial, view, tang) -> (tof, view, axial, tang)
            segments[seg] = arr[:, start : start + n].transpose(0, 2, 1, 3)
            start += n
        return cls(segments, name=name, extra=extra, min_tof=-(arr.shape[0] // 2), copy=copy)

    # ---- file loading -------------------------------------------------
    @classmethod
    def from_file(cls, path: str | os.PathLike[str]) -> ArraySource:
        """Load ``.npy`` (one segment, 3D or 4D) or ``.npz`` (keys ``segment_<n>``).
        Nothing else uses the arrays read here, so they are not copied."""
        path = Path(path)
        suffix = path.suffix.lower()
        if suffix in ARRAY_FILE_TYPES:
            _refuse_other_file(path, suffix)
        if suffix == NUMPY_ARRAY:
            extra = {"format": f"numpy {suffix} (treated as segment 0)"}
            return cls({0: np.load(path)}, name=path.name, extra=extra, copy=False)
        if suffix == NUMPY_ARCHIVE:
            with np.load(path) as z:
                if "as_array" in z.files:
                    if "axial_counts" not in z.files:
                        raise ValueError(
                            f"{path.name} has 'as_array' but no 'axial_counts' "
                            "(number of axial positions per segment, see the README)"
                        )
                    unknown = set(z.files) - {"as_array", "axial_counts", "segment_numbers"}
                    if unknown:
                        raise ValueError(f"unexpected keys {sorted(unknown)} in {path.name}")
                    return cls.from_stir_as_array(
                        z["as_array"],
                        z["axial_counts"],
                        z["segment_numbers"] if "segment_numbers" in z.files else None,
                        name=path.name,
                        extra={"format": f"numpy {suffix} (STIR ProjData.as_array layout)"},
                        copy=False,
                    )
                segs: dict[int, npt.NDArray[np.generic]] = {}
                key_of: dict[int, str] = {}
                for key in z.files:
                    m = re.fullmatch(r"segment_(-?\d+)", key)
                    if not m:
                        raise ValueError(
                            f"unexpected key {key!r} in {path.name}; use 'segment_<n>', "
                            "or 'as_array' + 'axial_counts' for STIR's ProjData.as_array() layout"
                        )
                    seg = int(m.group(1))
                    if seg in key_of:
                        raise ValueError(f"{path.name} has segment {seg} more than once ({key_of[seg]!r} and {key!r})")
                    key_of[seg] = key
                    segs[seg] = z[key]
            return cls(segs, name=path.name, extra={"format": f"numpy {suffix}"}, copy=False)
        raise ValueError(f"unsupported array file type: {path.suffix}")
