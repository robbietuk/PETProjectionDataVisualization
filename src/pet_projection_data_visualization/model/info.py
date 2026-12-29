# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Description of projection data and the interface every data source implements.

The model never talks to STIR directly: it only needs a ``ProjDataSource``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from .geometry import GeometryNote, ScannerGeometry
from .header import HeaderReport
from .stir_setup import StirInUse


class DataFormat(Enum):
    """How data that did not come from STIR was stored or made, if known. The view model has the words for it."""

    NUMPY_ARRAY = auto()  # .npy: one segment
    NUMPY_SEGMENTS = auto()  # .npz with an array for each segment
    NUMPY_STIR_LAYOUT = auto()  # .npz with what STIR's ``ProjData.as_array`` returns
    DEMO = auto()  # the synthetic phantom of ``sources/demo.py``


@dataclass
class FoundWhileReading:
    """What only shows when the values are read. Every copy of a ``ProjDataInfo`` keeps the same object, so all of
    them know what the source finds later."""

    rounded_counts: bool = False  # are there large counts that float32 cannot hold exactly?


@dataclass(frozen=True)
class ProjDataInfo:
    """Index ranges (inclusive) and descriptive metadata of a projection data set.

    Axial ranges depend on the segment, all other ranges do not.
    TOF bin numbers are whatever the source uses (STIR may use negative values);
    non-TOF data has a single bin, ``min_tof == max_tof``.
    """

    name: str
    min_segment: int
    max_segment: int
    min_view: int
    max_view: int
    min_tangential: int
    max_tangential: int
    axial_ranges: dict[int, tuple[int, int]]
    min_tof: int = 0
    max_tof: int = 0
    tof_mash_factor: int = 0  # how many of the scanner's TOF bins were added into one, if known. 0 for non-TOF data
    # (label, value) pairs from the caller who made the data, shown in the info panel as they are. What this
    # package knows about the data has a field of its own.
    extra: dict[str, str] = field(default_factory=dict)
    # where the bins lie in the scanner, if known; otherwise ``geometry_note`` says why not
    geometry: ScannerGeometry | None = None
    geometry_note: GeometryNote = GeometryNote.MISSING
    header: HeaderReport | None = None  # for data described by a text header that was checked
    stir: StirInUse | None = None  # for data that STIR read
    warnings: tuple[str, ...] = ()  # what the library that opened the file warned about, one line each
    path: str = ""  # of the file that STIR read; ``name`` is then the file's name without its folder
    scanner: str = ""  # its name, if known
    timing_resolution: float | None = None  # of the scanner, in ps, if known
    data_format: DataFormat | None = None
    masked_bins: int = 0  # how many bins the caller's masked arrays hide; their values are NaN
    tof_mash_factor_known: bool = False  # did the source say it, also if it is 0? The info panel then shows it
    found: FoundWhileReading = field(default_factory=FoundWhileReading)

    @property
    def segments(self) -> range:
        return range(self.min_segment, self.max_segment + 1)

    @property
    def tof_bins(self) -> range:
        return range(self.min_tof, self.max_tof + 1)

    @property
    def num_segments(self) -> int:
        return self.max_segment - self.min_segment + 1

    @property
    def num_views(self) -> int:
        return self.max_view - self.min_view + 1

    @property
    def num_tangential(self) -> int:
        return self.max_tangential - self.min_tangential + 1

    @property
    def num_tof_bins(self) -> int:
        return self.max_tof - self.min_tof + 1

    @property
    def is_tof(self) -> bool:
        """Are there TOF bins to choose from? See ``is_single_tof_bin`` for TOF data without that choice."""
        return self.num_tof_bins > 1

    @property
    def is_single_tof_bin(self) -> bool:
        """TOF data whose TOF bins were all added into one. It is shown like non-TOF data, but not called that."""
        return self.tof_mash_factor > 0 and self.num_tof_bins == 1

    def geometry_fits(self) -> bool:
        """Has ``geometry`` an entry for exactly the bins of this data?"""
        g = self.geometry
        return g is not None and (
            (g.min_view, len(g.phi)) == (self.min_view, self.num_views)
            and (g.min_tangential, len(g.s)) == (self.min_tangential, self.num_tangential)
            and {seg: (g.min_axial[seg], len(m)) for seg, m in g.m.items()}
            == {seg: (lo, hi - lo + 1) for seg, (lo, hi) in self.axial_ranges.items()}
            and (g.k is not None) == self.is_tof
            and (g.k is None or (g.min_tof, len(g.k)) == (self.min_tof, self.num_tof_bins))
        )

    def axial_range(self, segment: int) -> tuple[int, int]:
        return self.axial_ranges[segment]

    def num_axial(self, segment: int) -> int:
        lo, hi = self.axial_ranges[segment]
        return hi - lo + 1

    def expected_shape(self, segment: int) -> tuple[int, int, int]:
        """Shape of the array returned by ``get_segment``: (views, axial, tangential)."""
        return (self.num_views, self.num_axial(segment), self.num_tangential)

    @property
    def total_bins(self) -> int:
        return sum(self.num_views * self.num_axial(s) * self.num_tangential * self.num_tof_bins for s in self.segments)


class TofTooLargeError(OSError):
    """TOF data with more values in a TOF bin than the library that reads the file can count."""


@runtime_checkable
class ProjDataSource(Protocol):
    """What the viewer needs from a data provider."""

    info: ProjDataInfo

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """Return one segment for one TOF bin as float32, shape ``(views, axial, tangential)``.

        Index 0 along each axis corresponds to the ``min_*`` value in ``info``.

        Sources may also offer ``get_sinogram(segment, axial, tof_bin)`` returning one sinogram
        ``(views, tangential)``. It is optional (looked up with ``getattr``); when present the per-LOR TOF
        profile reads one sinogram per TOF bin instead of whole segments. ``get_viewgram(segment, view, tof_bin)``,
        returning ``(axial, tangential)``, is optional in the same way, for the profile in the other two images.
        A source whose segments are views of arrays that it keeps in memory anyway may say so with
        ``in_memory = True``: then they do not count towards the memory limit.
        """
        ...
